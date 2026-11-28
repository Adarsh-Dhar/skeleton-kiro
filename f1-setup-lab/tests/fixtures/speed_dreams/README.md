# Speed Dreams fixtures

Real files captured in task 3.3 from Speed Dreams v2.4.2 (Flathub `org.speed_dreams.SpeedDreams`, commit
`12dc365bb617cc4b6bbf21fe31be65533e208041d30f6482f0c0e2fe2a0a6940`), car `sc-cavallo-360`, track `jarama`,
3-lap practice, robot `simplix` idx 0. Each file has a `<name>.version` file next to it. None is hand-written.

| File | Role | Origin |
|---|---|---|
| `setup_sc-cavallo-360.xml` | Setup_File (car base setup) | `<datadir>/cars/models/sc-cavallo-360/sc-cavallo-360.xml`, unmodified |
| `category_Supercars.xml` | category ranges merged into the Setup_File | `<datadir>/cars/categories/Supercars.xml`, unmodified |
| `session_config_practice.xml` | Session_Config | `<localdir>/config/raceman/practice.xml` as edited by `make_raceman.py` (track, laps, one robot) and used for the result below |
| `result_practice_jarama_3laps.xml` | result file | `<localdir>/results/practice/results-<date>-<time>.xml` of the run |
| `stdout_practice_jarama_3laps_tl3.log` | log | stdout of that run, `-tl 3 -ts stdout` |

Command: `speed-dreams-2 -lc <localdir> -s practice -x -tl 3 -ts stdout`.
