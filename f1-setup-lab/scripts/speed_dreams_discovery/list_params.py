"""List every param in a Speed Dreams params XML with section path, unit, min, max, val, and whether it has min/max.
usage: list_params.py <file.xml> [only-adjustable]"""
import sys
import xml.etree.ElementTree as ET

only = len(sys.argv) > 2
def walk(e, path):
    for c in e:
        if c.tag == "section":
            walk(c, path + [c.get("name")])
        elif c.tag in ("attnum", "attstr"):
            a = c.attrib
            adj = "min" in a or "max" in a
            if only and not adj:
                continue
            print("/".join(path), "|", a.get("name"), "|", c.tag, "| unit=", a.get("unit", "-"), "| min=", a.get("min", "-"), "| max=", a.get("max", "-"), "| val=", a.get("val", "-"), *(["| in=" + a["in"]] if "in" in a else []))
ET.parse(sys.argv[1]).getroot().tag
walk(ET.parse(sys.argv[1]).getroot(), [])
