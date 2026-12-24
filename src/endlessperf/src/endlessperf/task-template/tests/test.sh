#!/bin/bash
# Public build and unit tests only. The job config runs the host verifier.
set -eu
cd {workdir}
echo 0 > /logs/verifier/reward.txt
bash {scripts}/build.sh
bash {scripts}/test.sh
echo 1 > /logs/verifier/reward.txt
