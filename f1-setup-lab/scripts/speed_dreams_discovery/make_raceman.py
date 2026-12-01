"""Create a one-robot Practice raceman file in a Speed Dreams localdir (task 3.1 experiments).

usage: make_raceman.py <localdir> <name> [laps]
Edits a copy of <localdir>/config/raceman/practice.xml with track jarama and robot simplix idx 0.
"""
import re
import sys
import xml.etree.ElementTree as ET

ld, name = sys.argv[1], sys.argv[2]
laps = sys.argv[3] if len(sys.argv) > 3 else "3"
# robot names are generated per localdir, so read idx 0 from the generated robot list

robots = ET.parse(f"{ld}/drivers/simplix/simplix.xml").getroot().find("section[@name='Robots']/section[@name='index']")
drv = next(x for x in robots if x.get("name") == "0").find("attstr[@name='name']").get("val")
src = f"{ld}/config/raceman/practice.xml"
s = open(src).read()
s = s.replace('<attstr name="name" val="espie"/>', '<attstr name="name" val="jarama"/>')
s = s.replace('<attnum name="laps" val="20"/>', f'<attnum name="laps" val="{laps}"/>')
s = re.sub(r'<section name="Drivers">.*?(?=\s*<section name="Configuration">)',
 f'''<section name="Drivers">
    <attnum name="maximum number" val="1"/>
    <attstr name="focused module" val=""/>
    <attnum name="focused idx" val="0"/>
    <section name="1">
      <attstr name="driver name" val="{drv}"/>
      <attnum name="idx" val="0"/>
      <attstr name="module" val="simplix"/>
    </section>
  </section>''', s, count=1, flags=re.S)
open(f"{ld}/config/raceman/{name}.xml", "w").write(s)  # name must be an existing raceman type: custom names are rejected ("No such race type")
