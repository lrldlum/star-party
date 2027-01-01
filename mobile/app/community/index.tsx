import { useRouter } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { Image, Pressable, ScrollView, Text, View } from "react-native";
import { SAMPLE_POSTS, sortCommunityPosts, type CommunityChip, type CommunitySort } from "../../src/communityFeed";
import { COMMUNITY_IMAGES } from "../../src/communityImages";
import { lockPortrait } from "../../src/landscapeLock";
import { AppearanceToggle } from "../../src/Appearance";
import { phone } from "../../src/phoneTokens";
import { font } from "../../src/theme";
import { themedSheet } from "../../src/themedStyles";
import { TabErrorBoundary } from "../../src/TabErrorBoundary";

const CHIPS: Array<{ id: CommunityChip; label: string }> = [
  { id: "all", label: "All" },
  { id: "deep-sky", label: "Deep Sky" },
  { id: "planetary", label: "Planetary" },
  { id: "wide", label: "Wide" },
];

function CommunityFeed() {
  const router = useRouter();
  const [sort, setSort] = useState<CommunitySort>("top");
  const [chip, setChip] = useState<CommunityChip>("all");
  useEffect(() => { void lockPortrait(); }, []);
  const posts = useMemo(() => sortCommunityPosts(SAMPLE_POSTS, sort, chip), [sort, chip]);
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
          <Image source={COMMUNITY_IMAGES[featured.image]} style={styles.heroImage} />
          <View style={styles.heroCopy}>
            <Text style={styles.heroKicker}>Featured · SAMPLE</Text>
            <Text style={styles.heroTitle}>{featured.title}</Text>
            <Text style={styles.heroMeta}>{featured.target} · {featured.author} · {featured.likes} likes</Text>
          </View>
        </Pressable>
      ) : null}
      <Text style={styles.section}>Judges' Selection</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.judgeRow}>
        {judges.map((post) => (
          <Pressable key={post.id} style={styles.judge} onPress={() => router.push(`/community/${post.id}` as never)} testID={`community-judge-${post.id}`}>
            <Image source={COMMUNITY_IMAGES[post.image]} style={styles.judgeImage} />
            <Text style={styles.judgeTitle}>{post.target}</Text>
            <Text style={styles.heroMeta}>{post.author}</Text>
          </Pressable>
        ))}
      </ScrollView>
      <Text style={styles.section}>Popular</Text>
      <View style={styles.grid}>
        {posts.map((post) => (
          <Pressable key={post.id} style={styles.tile} onPress={() => router.push(`/community/${post.id}` as never)} testID={`community-post-${post.id}`}>
            <Image source={COMMUNITY_IMAGES[post.image]} style={styles.tileImage} />
            <View style={styles.rankBadge}><Text style={styles.rank}>#{post.rank || "·"}</Text></View>
            <Text style={styles.sampleTiny}>SAMPLE</Text>
            <Text style={styles.tileTitle}>{post.target}</Text>
            <View style={styles.authorRow}>
              <View style={styles.avatar}><Text style={styles.avatarText}>{post.author.slice(0, 1)}</Text></View>
              <Text style={styles.heroMeta} numberOfLines={1}>{post.author}</Text>
              <Text style={styles.likes}>{post.likes}</Text>
            </View>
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
  hero: { borderRadius: 16, overflow: "hidden", backgroundColor: phone.surface, borderWidth: 1, borderColor: phone.line },
  heroImage: { width: "100%", height: 168 },
  heroCopy: { padding: 12, gap: 3 },
  heroKicker: { color: phone.teal, fontFamily: font.sb, fontSize: 11 },
  heroTitle: { color: phone.ink, fontFamily: font.b, fontSize: 18 },
  heroMeta: { color: phone.muted, fontFamily: font.r, fontSize: 12, flex: 1 },
  section: { color: phone.ink, fontFamily: font.b, fontSize: 15, marginTop: 4 },
  judgeRow: { gap: 8 },
  judge: { width: 148, backgroundColor: phone.surface, borderRadius: 12, overflow: "hidden", borderWidth: 1, borderColor: phone.line, paddingBottom: 8 },
  judgeImage: { width: "100%", height: 88 },
  judgeTitle: { color: phone.ink, fontFamily: font.b, fontSize: 14, paddingHorizontal: 8, paddingTop: 6 },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  tile: { width: "48%", backgroundColor: phone.surface, borderRadius: 14, overflow: "hidden", borderWidth: 1, borderColor: phone.line, paddingBottom: 8 },
  tileImage: { width: "100%", height: 112 },
  rankBadge: { position: "absolute", top: 8, left: 8, backgroundColor: "rgba(0,0,0,0.62)", borderRadius: 8, paddingHorizontal: 6, paddingVertical: 2 },
  rank: { color: "#FFFFFF", fontFamily: font.b, fontSize: 11 },
  sampleTiny: { position: "absolute", top: 8, right: 8, color: "#1a1208", backgroundColor: "#F5B841", overflow: "hidden", borderRadius: 6, paddingHorizontal: 5, fontFamily: font.b, fontSize: 9 },
  tileTitle: { color: phone.ink, fontFamily: font.b, fontSize: 14, paddingHorizontal: 8, paddingTop: 6 },
  authorRow: { flexDirection: "row", alignItems: "center", gap: 6, paddingHorizontal: 8, paddingTop: 4 },
  avatar: { width: 18, height: 18, borderRadius: 9, backgroundColor: phone.selected, alignItems: "center", justifyContent: "center" },
  avatarText: { color: phone.ink, fontFamily: font.b, fontSize: 10 },
  likes: { color: phone.teal, fontFamily: font.b, fontSize: 11 },
}));
