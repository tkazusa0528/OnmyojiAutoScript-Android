# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey


def _merge_area(area1, area2):
    xa, ya, wa, ha = area1
    xb, yb, wb, hb = area2
    x = min(xa, xb)
    y = min(ya, yb)
    x2 = max(xa + wa, xb + wb)
    y2 = max(ya + ha, yb + hb)
    return x, y, x2 - x, y2 - y

def merge_area(areas: list[tuple]) -> tuple:
    """
    合并多个区域
    :param areas:
    :return:
    """
    if not areas:
        return 0, 0, 0, 0
    area = areas[0]
    for i in range(1, len(areas)):
        area = _merge_area(area, areas[i])
    return area

