import { useLocalSearchParams, useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Image, Pressable, ScrollView, Text, View } from "react-native";
import { api } from "../../src/api";
import { SAMPLE_POSTS } from "../../src/communityFeed";
import { COMMUNITY_IMAGES } from "../../src/communityImages";
import { countLabel } from "../../src/countLabel";
import { lockPortrait } from "../../src/landscapeLock";
import { phone } from "../../src/phoneTokens";
import { font } from "../../src/theme";
import { themedSheet } from "../../src/themedStyles";
import { TabErrorBoundary } from "../../src/TabErrorBoundary";

type PartyDetail = {
  name?: string;
  created_at?: string;
  target?: { name?: string } | null;
  stack?: { accepted_count?: number; total_exposure?: number } | null;
};

function CommunityDetail() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();
  const post = SAMPLE_POSTS.find((item) => item.id === id) || SAMPLE_POSTS[0];
  const [party, setParty] = useState<PartyDetail | null>(null);
  const [likes, setLikes] = useState(post.likes);
  const [liked, setLiked] = useState(false);
  useEffect(() => { void lockPortrait(); }, []);
  useEffect(() => {
    if (!post.partyId) return;
    api(`/api/parties/${post.partyId}`).then((body) => setParty(body?.party || body)).catch(() => setParty(null));
  }, [post.partyId]);

  const frames = party?.stack?.accepted_count;
  const hours = party?.stack?.total_exposure != null ? (party.stack.total_exposure / 3600).toFixed(1) : post.integrationH.toFixed(1);

  return (
    <ScrollView style={styles.screen} contentContainerStyle={styles.content} testID="community-detail">
      <Pressable onPress={() => router.back()} style={styles.back}><Text style={styles.backText}>‹ Community</Text></Pressable>
      <Image source={COMMUNITY_IMAGES[post.image]} style={styles.hero} />
      <Text style={styles.sample}>SAMPLE post</Text>
      <Text style={styles.title}>{post.title}</Text>
      <Text style={styles.meta}>{party?.target?.name || post.target} · {party?.name || post.partyName || "Session"} · {(party?.created_at || post.createdAt).slice(0, 10)}</Text>
      <Text style={styles.meta}>{frames != null ? countLabel(frames, "frame") : countLabel(post.members.reduce((sum, row) => sum + row.subs, 0), "sub")} · {hours} h</Text>
      <Pressable style={styles.like} onPress={() => { setLiked((on) => !on); setLikes((n) => n + (liked ? -1 : 1)); }} testID="community-like">
        <Text style={styles.likeText}>{liked ? "Liked" : "Like"} · {likes}</Text>
      </Pressable>
      <Text style={styles.section}>Tagged members</Text>
      {post.members.map((member) => (
        <View key={member.userId} style={styles.credit} testID={`community-credit-${member.userId}`}>
          <Text style={styles.creditName}>{member.name} · {member.role}</Text>
          <Text style={styles.meta}>{member.rig} · {countLabel(member.subs, "sub")} · {member.integrationH.toFixed(1)} h</Text>
        </View>
      ))}
    </ScrollView>
  );
}

export default function CommunityDetailRoute() {
  return <TabErrorBoundary name="Community"><CommunityDetail /></TabErrorBoundary>;
}

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: phone.canvas },
  content: { padding: 16, gap: 8, paddingBottom: 28 },
  back: { minHeight: 44, justifyContent: "center" },
  backText: { color: phone.teal, fontFamily: font.sb, fontSize: 15 },
  hero: { width: "100%", height: 210, borderRadius: 16 },
  sample: { color: phone.amberInk, backgroundColor: phone.amber, alignSelf: "flex-start", overflow: "hidden", borderRadius: 8, paddingHorizontal: 8, paddingVertical: 3, fontFamily: font.b, fontSize: 11 },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 22 },
  meta: { color: phone.muted, fontFamily: font.r, fontSize: 13 },
  like: { minHeight: 44, alignSelf: "flex-start", paddingHorizontal: 14, borderRadius: 16, backgroundColor: phone.selected, justifyContent: "center" },
  likeText: { color: phone.ink, fontFamily: font.b, fontSize: 14 },
  section: { color: phone.ink, fontFamily: font.b, fontSize: 16, marginTop: 8 },
  credit: { backgroundColor: phone.surface, borderRadius: 12, padding: 10, borderWidth: 1, borderColor: phone.line },
  creditName: { color: phone.ink, fontFamily: font.sb, fontSize: 14 },
}));
