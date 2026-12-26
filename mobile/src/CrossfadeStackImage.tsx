import { useEffect, useRef, useState, type CSSProperties } from "react";
import { Animated, Image, Platform, StyleSheet, View, type ImageResizeMode, type ImageStyle, type StyleProp, type ViewStyle } from "react-native";
import { crossfadeDurationMs, ensureArrivalTokens, prefersReducedMotion } from "./subArrival";

type Common = {
  uri?: string | null;
  identity?: string | null;
  resizeMode?: ImageResizeMode;
  style?: StyleProp<ViewStyle>;
  imageStyle?: StyleProp<ImageStyle>;
  testID?: string;
  accessibilityLabel?: string;
  onReady?: (uri: string) => void;
};

/** Keep the previous live stack on screen and fade the next render over it. Never a blank flash. */
export function CrossfadeStackImage({
  uri, identity, resizeMode = "contain", style, imageStyle, testID = "live-preview", accessibilityLabel, onReady,
}: Common) {
  const [base, setBase] = useState<string | null>(null);
  const [incoming, setIncoming] = useState<string | null>(null);
  const fade = useRef(new Animated.Value(0)).current;
  const ident = useRef(identity ?? null);

  useEffect(() => { ensureArrivalTokens(); }, []);

  useEffect(() => {
    if ((identity ?? null) !== ident.current) {
      ident.current = identity ?? null;
      setBase(null);
      setIncoming(uri ?? null);
      fade.setValue(0);
    }
  }, [identity, uri, fade]);

  useEffect(() => {
    if (!uri) {
      setBase(null);
      setIncoming(null);
      fade.setValue(0);
      return;
    }
    if (!base) {
      setIncoming(uri);
      return;
    }
    if (uri !== base) setIncoming(uri);
  }, [uri, base, fade]);

  const finish = (next: string) => {
    const ms = crossfadeDurationMs(prefersReducedMotion());
    if (!base || ms <= 0) {
      setBase(next);
      setIncoming(null);
      fade.setValue(0);
      onReady?.(next);
      return;
    }
    fade.setValue(0);
    Animated.timing(fade, { toValue: 1, duration: ms, useNativeDriver: Platform.OS !== "web" }).start(({ finished }) => {
      if (!finished) return;
      setBase(next);
      setIncoming(null);
      fade.setValue(0);
      onReady?.(next);
    });
    onReady?.(next);
  };

  if (!uri && !base) return null;
  return (
    <View style={[styles.wrap, style]} pointerEvents="none">
      {base ? (
        <Image
          source={{ uri: base }}
          style={[styles.layer, imageStyle]}
          resizeMode={resizeMode}
          testID={testID}
          accessibilityLabel={accessibilityLabel}
        />
      ) : null}
      {incoming && incoming !== base ? (
        <Animated.Image
          key={incoming}
          source={{ uri: incoming }}
          style={[styles.layer, imageStyle, { opacity: base ? fade : 1 }]}
          resizeMode={resizeMode}
          onLoad={() => finish(incoming)}
          testID={base ? `${testID}-incoming` : testID}
        />
      ) : null}
    </View>
  );
}

type WebProps = {
  src?: string | null;
  identity?: string | null;
  alt?: string;
  testID?: string;
  className?: string;
  imgStyle?: CSSProperties;
  onReady?: (uri: string) => void;
};

/** Web live stack: previous frame stays painted while the next one fades in. */
export function CrossfadeStackPicture({
  src, identity, alt = "Live stack", testID = "live-image", className, imgStyle, onReady,
}: WebProps) {
  const [base, setBase] = useState<string | null>(null);
  const [incoming, setIncoming] = useState<string | null>(null);
  const [fadeIn, setFadeIn] = useState(false);
  const ident = useRef(identity ?? null);

  useEffect(() => { ensureArrivalTokens(); }, []);

  useEffect(() => {
    if ((identity ?? null) !== ident.current) {
      ident.current = identity ?? null;
      setBase(null);
      setIncoming(src ?? null);
      setFadeIn(false);
    }
  }, [identity, src]);

  useEffect(() => {
    if (!src) {
      setBase(null);
      setIncoming(null);
      setFadeIn(false);
      return;
    }
    if (!base) {
      setIncoming(src);
      return;
    }
    if (src !== base) {
      setIncoming(src);
      setFadeIn(false);
    }
  }, [src, base]);

  const reduced = prefersReducedMotion();
  const ms = crossfadeDurationMs(reduced);

  const onLoad = (next: string) => {
    if (!base || ms <= 0) {
      setBase(next);
      setIncoming(null);
      setFadeIn(false);
      onReady?.(next);
      return;
    }
    setFadeIn(true);
    window.setTimeout(() => {
      setBase(next);
      setIncoming(null);
      setFadeIn(false);
    }, ms);
    onReady?.(next);
  };

  if (!src && !base) return null;
  return (
    <div className={`sp-arrival-crossfade ${className || ""}`.trim()} data-testid={`${testID}-crossfade`}>
      {base ? <img src={base} alt={alt} data-testid={testID} style={imgStyle} /> : null}
      {incoming && incoming !== base ? (
        <img
          key={incoming}
          src={incoming}
          alt={alt}
          data-testid={base ? `${testID}-incoming` : testID}
          onLoad={() => onLoad(incoming)}
          style={{ ...imgStyle, opacity: base ? (fadeIn ? 1 : 0) : 1 }}
        />
      ) : null}
    </div>
  );
}

const styles = StyleSheet.create({
  wrap: { ...StyleSheet.absoluteFill, overflow: "hidden" },
  layer: { ...StyleSheet.absoluteFill, width: "100%", height: "100%" },
});
