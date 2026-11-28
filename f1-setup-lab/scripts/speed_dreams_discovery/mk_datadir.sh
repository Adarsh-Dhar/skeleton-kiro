# usage: mk_datadir.sh <dest>  -- datadir clone: symlink everything, copy only cars/ (the setup files)
D=/app/share/games/speed-dreams-2
DEST=$1
rm -rf "$DEST"; mkdir -p "$DEST"
for e in $D/*; do n=$(basename $e); [ "$n" = cars ] || ln -s "$e" "$DEST/$n"; done
mkdir -p "$DEST/cars"; ln -s $D/cars/categories "$DEST/cars/categories"
mkdir -p "$DEST/cars/models"; cp -r $D/cars/models/sc-cavallo-360 "$DEST/cars/models/"
