// Overlay of visible full-res tiles on the Live preview. Sits in the same transformed box as the
// preview image so pan/zoom stay aligned. Hidden until the parent says the view is zoomed.
import { Image, View } from "react-native";
import { tileKey, tileLayout, type TileId, type TileMeta } from "./progressiveTiles";

type Props = {
  meta: TileMeta | null;
  wanted: TileId[];
  tiles: Record<string, string>;
  revision: string | number;
  width: number;
  height: number;
};

export function ProgressiveTileLayer({ meta, wanted, tiles, revision, width, height }: Props) {
  if (!meta || wanted.length === 0) return null;
  return (
    <View pointerEvents="none" style={{ position: "absolute", left: 0, top: 0, width, height }} testID="live-tile-layer">
      {wanted.map((tile) => {
        const uri = tiles[tileKey(tile, revision)];
        if (!uri) return null;
        const box = tileLayout(tile, meta, width, height);
        return (
          <Image
            key={tileKey(tile, revision)}
            source={{ uri }}
            style={{ position: "absolute", left: box.left, top: box.top, width: box.width, height: box.height }}
            resizeMode="stretch"
          />
        );
      })}
    </View>
  );
}
