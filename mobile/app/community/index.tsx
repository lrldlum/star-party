import { useRouter } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { Pressable, ScrollView, Text, View } from "react-native";
import { SAMPLE_POSTS, sortCommunityPosts, type CommunityChip, type CommunitySort } from "../../src/communityFeed";
import { lockPortrait } from "../../src/landscapeLock";
import { AppearanceToggle } from "../../src/Appearance";
import { phone } from "../../src/phoneTokens";
import { font } from "../../src/theme";
import { themedSheet } from "../../src/themedStyles";
import { TabErrorBoundary } from "../../src/TabErrorBoundary";

const CHIPS: Array<{ id: CommunityChip; label: string }> = [
  { id: "all", label: "Top" },
  { id: "deep-sky", label: "Deep Sky" },
  { id: "planetary", label: "Planetary" },
  { id: "wide", label: "Wide" },
];

function CommunityFeed() {
  const router = useRouter();
  const [sort, setSort] = useState<CommunitySort>("top");
  const [chip, setChip] = useState<CommunityChip>("all");
  useEffect(() => { void lockPortrait(); }, []);
  const posts = useMemo(() => sortCommunityPosts(SAMPLE_POSTS, sort, chip === "all" ? "all" : chip), [sort, chip]);
  const featured = posts[0];
  const judges = posts.slice(0, 3);

  return (
    <ScrollView style={styles.screen} contentContainerStyle={styles.content} testID="community-feed">
      <View style={styles.head}>
        <Text style={styles.title}>Community</Text>
        <AppearanceToggle compact />
      </View>
      <Text style={styles.sample} testID="community-sample-banner">SAMPLE posts — not a live public feed</Text>
      <View style={styles.sortRow}>
        {(["top", "new"] as const).map((id) => (
          <Pressable key={id} onPress={() => setSort(id)} style={[styles.sort, sort === id && styles.sortOn]} testID={`community-sort-${id}`}>
            <Text style={[styles.sortText, sort === id && styles.sortTextOn]}>{id === "top" ? "Top" : "New"}</Text>
          </Pressable>
        ))}
      </View>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips}>
        {CHIPS.map((item) => (
          <Pressable key={item.id} onPress={() => setChip(item.id)} style={[styles.chip, chip === item.id && styles.chipOn]} testID={`community-chip-${item.id}`}>
            <Text style={[styles.chipText, chip === item.id && styles.chipTextOn]}>{item.label}</Text>
          </Pressable>
        ))}
      </ScrollView>
      {featured ? (
        <Pressable style={styles.hero} onPress={() => router.push(`/community/${featured.id}` as never)} testID="community-hero">
          <Text style={styles.heroKicker}>Featured · SAMPLE</Text>
          <Text style={styles.heroTitle}>{featured.title}</Text>
          <Text style={styles.heroMeta}>{featured.target} · {featured.author} · {featured.likes} likes</Text>
        </Pressable>
      ) : null}
      <Text style={styles.section}>Judges' Selection</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.judgeRow}>
        {judges.map((post) => (
          <Pressable key={post.id} style={styles.judge} onPress={() => router.push(`/community/${post.id}` as never)} testID={`community-judge-${post.id}`}>
            <Text style={styles.judgeTitle}>{post.target}</Text>
            <Text style={styles.heroMeta}>{post.author}</Text>
          </Pressable>
        ))}
      </ScrollView>
      <Text style={styles.section}>Popular</Text>
      <View style={styles.grid}>
        {posts.map((post) => (
          <Pressable key={post.id} style={styles.tile} onPress={() => router.push(`/community/${post.id}` as never)} testID={`community-post-${post.id}`}>
            <Text style={styles.rank}>#{post.rank || "·"} SAMPLE</Text>
            <Text style={styles.tileTitle}>{post.target}</Text>
            <Text style={styles.heroMeta}>{post.author} · {post.likes} likes</Text>
          </Pressable>
        ))}
      </View>
    </ScrollView>
  );
}

export default function CommunityRoute() {
  return <TabErrorBoundary name="Community"><CommunityFeed /></TabErrorBoundary>;
}

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: phone.canvas },
  content: { padding: 14, gap: 10, paddingBottom: 28 },
  head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 22 },
  sample: { color: phone.amberInk, backgroundColor: phone.amber, alignSelf: "flex-start", overflow: "hidden", borderRadius: 8, paddingHorizontal: 8, paddingVertical: 3, fontFamily: font.b, fontSize: 11 },
  sortRow: { flexDirection: "row", gap: 8 },
  sort: { minHeight: 36, paddingHorizontal: 12, borderRadius: 16, backgroundColor: phone.selected, justifyContent: "center" },
  sortOn: { backgroundColor: phone.teal },
  sortText: { color: phone.ink, fontFamily: font.sb, fontSize: 13 },
  sortTextOn: { color: "#FFFFFF" },
  chips: { gap: 8 },
  chip: { minHeight: 32, paddingHorizontal: 10, borderRadius: 14, backgroundColor: phone.selected, justifyContent: "center" },
  chipOn: { backgroundColor: phone.teal },
  chipText: { color: phone.ink, fontFamily: font.m, fontSize: 12 },
  chipTextOn: { color: "#FFFFFF" },
  hero: { backgroundColor: phone.surface, borderRadius: 14, padding: 14, borderWidth: 1, borderColor: phone.line, gap: 4 },
  heroKicker: { color: phone.teal, fontFamily: font.sb, fontSize: 11 },
  heroTitle: { color: phone.ink, fontFamily: font.b, fontSize: 18 },
  heroMeta: { color: phone.muted, fontFamily: font.r, fontSize: 12 },
  section: { color: phone.ink, fontFamily: font.b, fontSize: 15, marginTop: 4 },
  judgeRow: { gap: 8 },
  judge: { width: 140, backgroundColor: phone.surface, borderRadius: 12, padding: 10, borderWidth: 1, borderColor: phone.line },
  judgeTitle: { color: phone.ink, fontFamily: font.b, fontSize: 14 },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  tile: { width: "48%", backgroundColor: phone.surface, borderRadius: 12, padding: 10, borderWidth: 1, borderColor: phone.line, gap: 4 },
  rank: { color: phone.teal, fontFamily: font.b, fontSize: 11 },
  tileTitle: { color: phone.ink, fontFamily: font.b, fontSize: 14 },
}));
