from psd_tools.api.blend_range import BlendRangeChannel

print("scenario 1: read example values, change the first pair, write them back")
raw = [(0x2814, 0xDCC8), (0x4632, 0xF0E6)]
channel = BlendRangeChannel.from_raw(raw)


def values(item):
    return (
        item.this_layer_black,
        item.this_layer_white,
        item.underlying_black,
        item.underlying_white,
    )


print("read:", values(channel))
assert values(channel) == ((20, 40), (200, 220), (50, 70), (230, 240))
print("written back unchanged:", channel.to_raw(), "equal to the input:", [tuple(pair) for pair in channel.to_raw()] == raw)
assert [tuple(pair) for pair in channel.to_raw()] == raw
channel.this_layer_black = (25, 45)
print("after the edit:", channel.this_layer_black, "written:", [tuple(map(hex, pair)) for pair in channel.to_raw()])
assert [tuple(pair) for pair in channel.to_raw()] == [(0x2D19, 0xDCC8), (0x4632, 0xF0E6)]

print("scenario 2: standard settings, written and read again")
default = BlendRangeChannel.default()
print("written:", default.to_raw())
for item in (default, BlendRangeChannel.from_raw(default.to_raw())):
    print("default:", values(item), "is default:", item.is_default)
    print("split sliders:", item.this_layer_black_split, item.this_layer_white_split, item.underlying_black_split, item.underlying_white_split)
    assert values(item) == ((0, 0), (255, 255), (0, 0), (255, 255)) and item.is_default
    assert not (
        item.this_layer_black_split
        or item.this_layer_white_split
        or item.underlying_black_split
        or item.underlying_white_split
    )
assert [tuple(pair) for pair in default.to_raw()] == [(0, 65535), (0, 65535)]
print("both scenarios passed")
