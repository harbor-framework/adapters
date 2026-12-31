# Failure case: read a folder by its absolute path. Runs the same case on the old
# code (the base commit) and on the current code, in copies of the repository.
set -e
mkdir /tmp/old-code
cd /app
git archive HEAD | tar -x -C /tmp/old-code
cp -a /app /tmp/new-code
# The existing unit tests of these functions still use the old signatures, and Go
# compiles a package's tests together. Leave them out of this copy only.
rm /tmp/new-code/scanner/walk_dir_tree_test.go

write_test() {
  cat > "$1/scanner/focused_check_test.go" <<GO
package scanner

import (
	"context"
	"os"
	"path/filepath"
	"testing"
)

func TestFocusedCheck(t *testing.T) {
	root := t.TempDir()
	album := filepath.Join(root, "Album")
	if err := os.Mkdir(album, 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(album, "song.mp3"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	_, stats, err := loadDir($2)
	if err != nil {
		t.Fatalf("loadDir on an absolute path failed: %v", err)
	}
	t.Logf("loadDir on an absolute path found %d audio file", stats.AudioFilesCount)
	if stats.AudioFilesCount != 1 {
		t.Fatal("expected 1 audio file")
	}
}
GO
}

write_test /tmp/old-code 'context.Background(), os.DirFS(root), album'
write_test /tmp/new-code 'context.Background(), album'

echo "== old code (base commit)"
cd /tmp/old-code
if go test ./scanner -run '^TestFocusedCheck$' -count=1 -v 2>&1 | tail -12; [ "${PIPESTATUS[0]}" -eq 0 ]; then
  echo "unexpected: the old code passed"
  exit 1
fi
echo "== current code"
cd /tmp/new-code
go test ./scanner -run '^TestFocusedCheck$' -count=1 -v 2>&1 | tail -12
exit "${PIPESTATUS[0]}"
