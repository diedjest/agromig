"""Общий стиль раскрытых списков в журнале, расчёте и сравнении.

Фон и текст для обычных, наведённых и выбранных строк заданы вместе,
чтобы контраст сохранялся при смене системной палитры.
"""

COMBO_POPUP_STYLE = """
QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #203732;
    border: 1px solid #9BAC9F;
    selection-background-color: #116657;
    selection-color: #FFFFFF;
    outline: 0;
}
QComboBox QAbstractItemView::item {
    padding: 4px 8px;
}
QComboBox QAbstractItemView::item:hover:!selected {
    background-color: #DFEDE4;
    color: #203732;
}
QComboBox QAbstractItemView::item:selected {
    background-color: #116657;
    color: #FFFFFF;
}
"""
