from dataclasses import dataclass

from cattrs import Converter


@dataclass
class Profile:
    name: str
    age: int = 18


converter = Converter()
first = converter.partial_structure({"name": "Ada", "age": "bad"}, Profile)
print("bad age:", first.value, "failed:", set(first.failed_fields), "complete:", first.is_complete)
assert first.value == Profile("Ada", 18) and first.failed_fields == {"age"}
assert first.structured_fields == {"name"} and not first.is_complete
second = first.refine({"age": "21"})
print("after the correction:", second.value, "complete:", second.is_complete)
assert second.value == Profile("Ada", 21) and second.is_complete
assert first.value == Profile("Ada", 18)
third = converter.partial_structure({"age": 20}, Profile)
print("missing name:", third.value, "failed:", set(third.failed_fields))
assert third.value is None and "name" in third.failed_fields
print("both scenarios passed")
