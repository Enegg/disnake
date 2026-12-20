# SPDX-License-Identifier: MIT

from disnake.ui import (
    ActionRow,
    Button,
    Label,
    Separator,
    StringSelect,
    TextInput,
)

button1 = Button()
button2 = Button()
button3 = Button()
select = StringSelect()
text_input = TextInput()
separator = Separator()
label__text = Label("a", text_input)
label__select = Label("a", select)


class TestActionRow:
    def test_dunder(self) -> None:
        r = ActionRow(button1, button2)
        assert r[1] is button2

        del r[0]
        assert r.children == [button2]
