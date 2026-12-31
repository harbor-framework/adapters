# Focused check of the current code. The temporary test file is removed afterwards.
set -e
cd /app
file=applications/mail/src/app/helpers/focusedCheck.test.ts
trap 'rm -f "/app/$file"' EXIT
cat > "$file" <<'TS'
import { Element } from '../models/element';
import { isFromProton } from './elements';

describe('isFromProton', () => {
    it.each([
        [1, true],
        [0, false],
    ])('IsProton = %s returns %s for a message and a conversation', (IsProton, expected) => {
        const message = { ConversationID: 'conversation', IsProton } as Element;
        const conversation = { IsProton } as Element;
        expect(isFromProton(message)).toBe(expected);
        expect(isFromProton(conversation)).toBe(expected);
    });
});
TS
yarn workspace proton-mail test --runInBand --ci --coverage=false --testPathPattern=focusedCheck --verbose 2>&1 | tail -25
exit "${PIPESTATUS[0]}"
