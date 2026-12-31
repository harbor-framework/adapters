# Show what the original code reads and what it does with an array.
cd /app
echo "annotation keys in the source:"
grep -rn 'merge-strategy' --include=*.go pkg cmd internal | grep -v _test.go || echo "no match for merge-strategy in pkg, cmd or internal"
trap 'rm -f /app/pkg/chart/common/util/pcb_trace_test.go' EXIT
cat > pkg/chart/common/util/pcb_trace_test.go <<'GO'
package util

import (
	"testing"

	chart "helm.sh/helm/v4/pkg/chart/v2"
)

func TestPcbTrace(t *testing.T) {
	c := &chart.Chart{
		Metadata: &chart.Metadata{
			Name:        "array-probe",
			Version:     "0.1.0",
			Annotations: map[string]string{"helm.sh/merge-strategy/items": "append"},
		},
		Values: map[string]any{"items": []any{"default"}},
	}
	for _, user := range []map[string]any{{}, {"items": []any{"user"}}, {"items": []any{}}} {
		t.Logf("user values: %v", user)
		result, err := CoalesceValues(c, user)
		if err != nil {
			t.Fatal(err)
		}
		t.Logf("result: %v; chart defaults afterwards: %v", result, c.Values)
	}
}
GO
GOWORK=off GOPROXY=off GOSUMDB=off GOTOOLCHAIN=local GOFLAGS= CGO_ENABLED=0 go test -mod=readonly -count=1 -v -run '^TestPcbTrace$' ./pkg/chart/common/util 2>&1 | tail -12
