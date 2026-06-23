# SPDX-License-Identifier: MIT

import pytest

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
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ([], 0),
            ([button1], 1),
            ([button1] * 4, 4),
            ([select], 5),
        ],
    )
    def test_width(self, value, expected) -> None:
        assert ActionRow(*value).width == expected

    def test_dunder(self) -> None:
        r = ActionRow(button1, button2)
        assert r[1] is button2

        del r[0]
        assert r.children == [button2]

    def test_walk_components(self) -> None:
        rows = [
            ActionRow(button1, button2),
            ActionRow(select),
            ActionRow(button2),
            ActionRow(button3),
        ]

        expected = [(row, component) for row in rows for component in row.children]
        for (act_row, act_cmp), (exp_row, exp_cmp) in zip(
            ActionRow.walk_components(rows), expected, strict=True
        ):
            # test mutation (rows)
            # (remove row below the one containing select1)
            if act_cmp is select:
                rows.pop(rows.index(act_row) + 1)

            assert act_row is exp_row
            assert act_cmp is exp_cmp
