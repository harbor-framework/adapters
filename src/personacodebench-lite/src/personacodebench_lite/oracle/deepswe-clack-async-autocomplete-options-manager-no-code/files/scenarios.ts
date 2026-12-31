import { expect, test, vi } from 'vitest';
import { default as AutocompletePrompt } from '../../src/prompts/autocomplete.js';
import { MockReadable } from '../mock-readable.js';
import { MockWritable } from '../mock-writable.js';

async function run(found: { value: string; label: string }[], extra: object) {
	let finish: (value: typeof found) => void = () => {};
	const pending = new Promise<typeof found>((resolve) => {
		finish = resolve;
	});
	const calls: unknown[][] = [];
	const render = vi.fn(() => 'foo');
	const instance = new AutocompletePrompt({
		input: new MockReadable(),
		output: new MockWritable(),
		render,
		debounceMs: 0,
		options: async (...args: unknown[]) => {
			calls.push(args);
			return pending;
		},
		...extra,
	} as any);
	expect(render).not.toHaveBeenCalled();
	instance.prompt();
	await new Promise((resolve) => setTimeout(resolve, 20));
	expect(calls.length).toBe(1);
	expect(calls[0][0]).toBe('');
	expect((calls[0][1] as any).signal).toBeInstanceOf(AbortSignal);
	expect(instance.loading).toBe(true);
	console.log('constructor renders: 0; while pending: resolver calls', calls.length, 'search', JSON.stringify(calls[0][0]), 'AbortSignal given: true, loading', instance.loading);
	finish(found);
	await new Promise((resolve) => setTimeout(resolve, 20));
	expect(calls.length).toBe(1);
	expect(instance.loading).toBe(false);
	expect(instance.filteredOptions).toEqual(found);
	console.log('after the answer: resolver calls', calls.length, 'loading', instance.loading, 'filteredOptions', JSON.stringify(instance.filteredOptions), 'searchTooShort', instance.searchTooShort, 'loadError', instance.loadError);
	return instance;
}

test('the first lookup shows Alpha and is made only once', async () => {
	await run([{ value: 'alpha', label: 'Alpha' }], {});
});

test('an empty search still looks up once and shows an empty list', async () => {
	const instance = await run([], { minSearchLength: 3 });
	expect(instance.searchTooShort).toBe(false);
	expect(instance.loadError).toBeUndefined();
});
