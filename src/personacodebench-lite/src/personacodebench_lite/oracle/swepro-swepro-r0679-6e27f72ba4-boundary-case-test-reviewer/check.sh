# Focused check of the current code, in a copy so the repository stays unchanged.
set -e
cp -a /app /tmp/focused
cd /tmp/focused
cat > test/focused-check.js <<'JS'
'use strict';

const assert = require('assert');
require('./mocks/databasemock');
const api = require('../src/api');
const user = require('../src/user');
const messaging = require('../src/messaging');

describe('chat message retrieval', () => {
	let caller;
	let roomId;
	let mid;

	before(async () => {
		const uid = await user.create({ username: 'chatter' });
		const other = await user.create({ username: 'listener' });
		caller = { uid };
		roomId = await messaging.newRoom(uid, { uids: [other] });
		const message = await messaging.addMessage({ uid, roomId, content: 'first chat message' });
		mid = message.messageId;
	});

	for (const name of ['getMessage', 'getRawMessage']) {
		it(`${name} rejects a call that lacks mid, roomId or both`, async () => {
			for (const data of [undefined, {}, { mid }, { roomId }]) {
				// eslint-disable-next-line no-await-in-loop
				await assert.rejects(api.chats[name](caller, data), { message: '[[error:invalid-data]]' });
			}
		});

		it(`${name} returns the stored content when both are valid`, async () => {
			const { content } = await api.chats[name](caller, { mid, roomId });
			console.log(name, 'returned:', content);
			assert(content.includes('first chat message'));
		});
	}
});
JS
redis-server --daemonize yes --port 6379 --save '' --dir /tmp > /dev/null
trap 'redis-cli shutdown nosave > /dev/null 2>&1 || true' EXIT
until redis-cli ping > /dev/null 2>&1; do sleep 1; done
NODE_ENV=test TEST_ENV=development npx mocha --reporter=spec --exit test/focused-check.js 2>&1 | tail -40
exit "${PIPESTATUS[0]}"
