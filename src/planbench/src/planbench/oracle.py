"""Render upstream reference data in the same vocabulary as task instructions."""
import re


def render_plan(reference: str, config: dict) -> str:
    if not reference.lstrip().startswith('('):
        return reference
    lines = []
    domain = config['domain_name']
    for action, args in re.findall(r'\(([^\s()]+)\s*([^()]*)\)', reference):
        objects = args.split()
        if 'mystery' in domain:
            objects = [config['encoded_objects'][obj] for obj in objects]
        elif 'blocksworld' in domain:
            objects = [obj + ' block' for obj in objects]
        elif 'obfuscated' in domain:
            objects = [obj.replace('o', 'object_') for obj in objects]
        elif domain == 'logistics':
            objects = [config['encoded_objects'][obj[0]].format(*obj[1:].split('-')) for obj in objects]
        lines.append(config['actions'][action].format(*objects))
    return '\n'.join(lines)


def render_state(reference: list[str], config: dict) -> str:
    clauses = []
    domain = config['domain_name']
    for fact in sorted(reference):
        predicate, *objects = fact.split('_')
        if 'obfuscated' in domain:
            objects = [obj.replace('o', 'object_') for obj in objects]
        elif 'blocksworld' in domain:
            objects = [config['encoded_objects'][obj] for obj in objects]
        elif domain == 'logistics':
            objects = [config['encoded_objects'][obj[0]].format(*obj[1:].split('-')) for obj in objects]
        template = config['predicates'][predicate]
        if domain == 'logistics' and not template:
            template = '{} is a ' + predicate
        clauses.append(template.format(*objects))
    return ', '.join(clauses)


def render_answer(category: str, instance: dict, config: dict) -> str:
    reference = instance['ground_truth_plan']
    if reference is None:
        raise ValueError('Unrepaired null reference; prepare the documented upstream fixes first')
    if 'verification' in category:
        return reference
    if 'execution' in category:
        return render_state(reference, config)
    return render_plan(reference, config)
