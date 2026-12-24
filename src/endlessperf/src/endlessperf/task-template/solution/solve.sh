#!/bin/bash
set -eu
cd {repo}
git apply --whitespace=nowarn /solution/reference.patch
