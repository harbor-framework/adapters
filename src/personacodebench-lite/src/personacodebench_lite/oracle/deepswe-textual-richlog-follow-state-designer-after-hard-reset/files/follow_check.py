"""Check follow state and viewport position in both log widgets."""

import asyncio

from textual.app import App
from textual.widgets import Log, RichLog


class Demo(App):
    def compose(self):
        yield Log(id="log")
        yield RichLog(id="rich")

    def on_mount(self):
        for widget in self.query("Log, RichLog"):
            widget.styles.height = 4


async def main():
    app = Demo()
    async with app.run_test(size=(40, 12)) as pilot:
        for widget in (app.query_one("#log"), app.query_one("#rich")):
            add = widget.write_line if isinstance(widget, Log) else widget.write
            for number in range(12):
                add(f"row-{number:02d}")
            await pilot.pause()
            widget.follow_end()
            await pilot.pause()
            assert widget.is_following_end and widget.scroll_y == widget.max_scroll_y
            widget.scroll_to(y=2, animate=False)
            await pilot.pause()
            assert (widget.is_following_end, widget.scroll_y) == (False, 2)
            add("row-12")
            await pilot.pause()
            assert (widget.is_following_end, widget.scroll_y) == (False, 2)
            widget.follow_end()
            await pilot.pause()
            assert widget.is_following_end
            print(
                type(widget).__name__,
                "stayed at line 2 after a new row, then followed again",
            )


asyncio.run(main())
