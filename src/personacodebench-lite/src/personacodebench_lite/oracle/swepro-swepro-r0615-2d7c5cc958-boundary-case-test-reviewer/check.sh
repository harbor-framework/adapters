# Focused check of the current code, in a copy so the repository stays unchanged.
set -e
cp -a /app /tmp/focused
cd /tmp/focused
cat > test/focused-check.js <<'JS'
'use strict';

const assert = require('assert');
const db = require('./mocks/databasemock');
const helpers = require('./helpers');
const user = require('../src/user');
const categories = require('../src/categories');

describe('POST /api/v3/topics from one user', () => {
	it('accepts one of 5 overlapping requests and answers 400 bad-request to the rest', async () => {
		await user.create({ username: 'poster', password: '123456' });
		const { jar } = await helpers.loginUser('poster', '123456');
		const { cid } = await categories.create({ name: 'Focused check' });
		const before = parseInt(await db.getObjectField('global', 'topicCount'), 10) || 0;
		const results = await Promise.all([1, 2, 3, 4, 5].map(async () => {
			const { res, body } = await helpers.request('post', '/api/v3/topics', {
				form: { cid, title: 'topic title', content: 'the content' },
				jar,
				json: true,
			});
			return `${res.statusCode} ${body.status.code}`;
		}));
		const after = parseInt(await db.getObjectField('global', 'topicCount'), 10);
		console.log('responses:', results.sort().join(', '), '| topics created:', after - before);
		assert.deepStrictEqual(results, ['200 ok', ...Array(4).fill('400 bad-request')]);
		assert.strictEqual(after - before, 1);
	});
});
JS
redis-server --daemonize yes --port 6379 --save '' --dir /tmp > /dev/null
trap 'redis-cli shutdown nosave > /dev/null 2>&1 || true' EXIT
until redis-cli ping > /dev/null 2>&1; do sleep 1; done
NODE_ENV=test TEST_ENV=development npx mocha --reporter=spec --exit test/focused-check.js 2>&1 | tail -40
exit "${PIPESTATUS[0]}"
