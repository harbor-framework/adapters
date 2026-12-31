import asyncio

import httpx


def response(content):
    return httpx.Response(
        200, headers={"Content-Type": "multipart/mixed; boundary=b"}, content=content
    )


async def collect(content):
    return [part async for part in response(content).aiter_multipart()]


print("scenario 1: one text/plain part with the content hello, sync and async")
one = b"--b\r\nContent-Type: text/plain\r\n\r\nhello\r\n--b--\r\n"
for name, parts in (
    ("normal", list(response(one).iter_multipart())),
    ("async", asyncio.run(collect(one))),
):
    print(name, [(part.headers.multi_items(), part.content) for part in parts])
    assert len(parts) == 1 and isinstance(parts[0], httpx.MultipartPart)
    assert isinstance(parts[0].headers, httpx.Headers)
    assert parts[0].headers.multi_items() == [("content-type", "text/plain")]
    assert parts[0].content == b"hello"
print("scenario 2: only the closing delimiter, sync and async")
empty = b"--b--\r\n"
counts = len(list(response(empty).iter_multipart())), len(asyncio.run(collect(empty)))
print("empty message, parts:", counts)
assert counts == (0, 0)
print("both scenarios passed")
