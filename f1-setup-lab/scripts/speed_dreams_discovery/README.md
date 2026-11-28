# Speed Dreams discovery lab (spec f1-speed-dreams-simulation, task 3.1)

Linux container for running Speed Dreams on a Mac. Speed Dreams is not in apt; Flathub ships x86_64 only, so the
image is `linux/amd64` (emulated on Apple Silicon). `flatpak run` fails under emulation (bwrap), so `sd_env.sh`
runs the installed files directly through the runtime's dynamic loader.

```sh
./run_lab.sh build      # docker build (about 5 minutes; apt over https)
./run_lab.sh install    # flatpak install into docker volume sd-flatpak (about 400 MB)
./run_lab.sh start      # container sd-lab, mounts this directory at /lab
./run_lab.sh baseline 3 # fresh localdir, 3 laps of Jarama, prints the result XML
./run_lab.sh stop       # remove the container
./run_lab.sh clean      # also remove the volume and image
```

Files: `make_raceman.py` (one-robot practice session), `run_dd.sh` + `mk_datadir.sh` (setup injection through a
private `--datadir`), `list_params.py` (min/max/unit lister), `out/` (scratch results from the 3.1 run).
Findings are in `.kiro/specs/f1-speed-dreams-simulation/design.md`, section Discovery Findings.
