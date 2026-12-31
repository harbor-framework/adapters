import { afterEach, expect, it, vi } from "vitest";
import { createFetch } from "../src/index.ts";

afterEach(() => {
  vi.restoreAllMocks();
});

function failing() {
  return vi.fn(async () => Response.json({ ok: false }, { status: 503 }));
}

it("a normal reply still works", async () => {
  const fetch = vi.fn(async () => Response.json({ ok: true }));
  expect(await createFetch({ fetch })("https://healthy.example/")).toEqual({ ok: true });
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("the third request is stopped before it reaches the failing service", async () => {
  vi.spyOn(Date, "now").mockReturnValue(1_000_000);
  const fetch = failing();
  const client = createFetch({ fetch });
  const options = {
    retry: 0,
    circuitBreaker: { threshold: 2, cooldown: 30_000, failureStatusCodes: [503] },
  };
  await expect(client("https://unhealthy.example/a", options)).rejects.toThrow("503");
  await expect(client("https://unhealthy.example/b", options)).rejects.toThrow("503");
  expect(fetch).toHaveBeenCalledTimes(2);
  await expect(client("https://unhealthy.example/c", options)).rejects.toThrow(
    "Circuit breaker is open"
  );
  expect(fetch).toHaveBeenCalledTimes(2);
  console.log("scenario 1: threshold 2, requests /a and /b failed with 503, /c was rejected with 'Circuit breaker is open'; calls that reached the service:", fetch.mock.calls.length);
});

it.each([{}, { circuitBreaker: false as const }])(
  "without the protection every request goes through (%o)",
  async (extra) => {
    const fetch = failing();
    const client = createFetch({ fetch });
    for (let index = 0; index < 6; index++) {
      const error = await client("https://unhealthy.example/", { retry: 0, ...extra }).catch(
        (error_) => error_
      );
      expect(error.status).toBe(503);
      expect(error.message).not.toContain("Circuit breaker is open");
    }
    expect(fetch).toHaveBeenCalledTimes(6);
    console.log("scenario 2: setting", JSON.stringify(extra), "- all 6 requests failed with 503, none with a circuit message; calls that reached the service:", fetch.mock.calls.length);
  }
);
