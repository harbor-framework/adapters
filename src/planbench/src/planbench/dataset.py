"""Read the checked-in PlanBench tasks without regenerating their prompts."""
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass
class PlanBenchTask:
    task_id: str
    domain: str
    category: str
    instance: dict
    config: dict
    domain_path: Path
    problem_path: Path
    parity: bool

    @property
    def prompt(self) -> str:
        return self.instance['query']


def load_tasks(source_dir: Path, split: str = 'full') -> list[PlanBenchTask]:
    if split not in ('full', 'parity'):
        raise ValueError(f'Unknown split: {split}')
    root = source_dir / 'plan-bench'
    tasks = []
    for path in sorted((root / 'prompts').glob('*/*.json')):
        data = json.loads(path.read_text())
        config = yaml.safe_load((root / 'configs' / f'{path.parent.name}.yaml').read_text())
        instances = data['instances']
        ids = [r['instance_id'] for r in instances]
        if len(ids) != len(set(ids)):
            raise ValueError(f'Duplicate instance IDs: {path}')
        ranked = sorted(ids, key=lambda i: hashlib.sha256(
            f'planbench-parity-42:{path.parent.name}:{path.stem}:{i}'.encode()).hexdigest())
        selected = set(ranked[:math.ceil(len(ids) / 10)])
        instance_dir = config['generalized_instance_dir'] if 'plan_generalization' in path.stem else config['instance_dir']
        for row in instances:
            parity = row['instance_id'] in selected
            if split == 'parity' and not parity:
                continue
            task_id = f"planbench-{path.parent.name}-{path.stem}-{row['instance_id']}".replace('_', '-')
            domain_path = root / 'instances' / config['domain_file']
            problem_path = root / 'instances' / instance_dir / config['instances_template'].format(row['instance_id'])
            for required in (domain_path, problem_path):
                if not required.is_file():
                    raise FileNotFoundError(required)
            tasks.append(PlanBenchTask(task_id, path.parent.name, path.stem, row, config,
                                       domain_path, problem_path, parity))
    if not tasks:
        raise ValueError(f'No PlanBench prompt files found in {root}')
    return tasks
