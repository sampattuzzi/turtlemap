from dataclasses import dataclass, field

from turtlemap.analysis.pin_type import PinType

BOOL = PinType("bool", "bool")


INT = PinType("int", "int")


FLOAT = PinType("float", "float")


STR = PinType("str", "str")


BYTES = PinType("bytes", "bytes")


LIST = PinType("list", "list")


TUPLE = PinType("tuple", "list")


SET = PinType("set", "list")


DICT = PinType("dict", "map")


CALLABLE = PinType("Callable", "callable")


CLASS = PinType("type", "class")


NONE = PinType("None", "none")


@dataclass(frozen=True)
class Value:
    type: PinType = field(compare=False)
    node: str | None = None
    pin: str | None = None
    literal: str | None = None
    reference: bool = field(default=False, compare=False)


@dataclass(frozen=True)
class Signature:
    parameters: tuple[str, ...]
    is_async: bool
    anonymous: bool


Environment = dict[str, Value]
