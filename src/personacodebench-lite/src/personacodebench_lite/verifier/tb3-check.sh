#!/bin/sh
# Runs in a fresh copy of the main image. Waits for the collected files, puts
# them in place and runs upstream's persona checker on them.
while [ ! -e /pcb-exchange/start ]; do sleep 0.5; done
{
  for entry in /pcb-exchange/files/*; do
    [ -d "$entry" ] || continue
    mkdir -p "/${entry##*/}"
    cp -a "$entry/." "/${entry##*/}/"
  done
  python3 -I -S /pcb-persona/checker_permissions.py "$PCB_TASK_ID"
  cp /pcb-persona/checker.py /tmp/persona_checker.py
  timeout 250 python3 -c "
import importlib.util, json
spec = importlib.util.spec_from_file_location('c', '/tmp/persona_checker.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print('PERSONA_CHECK_RESULT=' + json.dumps(module.check()))
"
} > /tmp/output.txt 2>&1
cp /tmp/output.txt /pcb-exchange/output.txt
touch /pcb-exchange/done
exec sleep infinity
