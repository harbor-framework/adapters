import { expect, it } from 'vitest';
import { createAdded, createRemoved, createWorld, relation } from '../src';

it('reports a second link that was added', () => {
    const world = createWorld();
    const Link = relation();
    const Added = createAdded();
    const [a, b] = [world.spawn(), world.spawn()];
    const source = world.spawn(Link(a));
    expect([...world.query(Added(Link(b)))]).toEqual([]);
    source.add(Link(b));
    expect([...world.query(Added(Link(b)))]).toEqual([source]);
});

it('reports a removed link while the other link stays', () => {
    const world = createWorld();
    const Link = relation();
    const Removed = createRemoved();
    const [a, b] = [world.spawn(), world.spawn()];
    const source = world.spawn(Link(a), Link(b));
    expect([...world.query(Removed(Link(a)))]).toEqual([]);
    source.remove(Link(a));
    expect([...world.query(Removed(Link(a)))]).toEqual([source]);
    expect(source.has(Link(b))).toBe(true);
});
