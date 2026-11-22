import { test } from "node:test";
import assert from "node:assert/strict";
import { chatDraftId } from "../src/chatDraft";

test("a resend of the same composed message keeps its client id; new text gets a new one", () => {
  const a = chatDraftId(null, "Clear skies");
  assert.ok(a.id.length >= 16);
  assert.equal(chatDraftId(a, "Clear skies").id, a.id); // retap after a failed send / reconnect
  const b = chatDraftId(a, "Clear skies!");
  assert.notEqual(b.id, a.id);
  assert.notEqual(chatDraftId(null, "Clear skies").id, a.id); // sent, then typed again on purpose: new message
});
