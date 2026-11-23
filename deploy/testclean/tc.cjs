// Star Party test cleanup, node side. No-op when the run has no registry (TC_REG unset).
//   const tc = require('/workspace/astro/repo/deploy/testclean/tc.cjs');
//   tc.account('upx@example.com', API, { user_id, party_ids: [pid] });  tc.path('/tmp/sp-test.x');  tc.pid(child.pid);
const fs = require('fs');
function add(kind, obj) {
  const reg = process.env.TC_REG;
  if (!reg) return false;
  fs.appendFileSync(reg, JSON.stringify({ kind, ...obj, t: Date.now() / 1000 }) + '\n');
  return true;
}
module.exports = {
  add,
  account: (email, api, extra = {}) => add('account', { email: String(email).toLowerCase(), api, ...extra }),
  path: (p, contentsOnly = false) => add('path', { path: require('path').resolve(p), contents_only: contentsOnly }),
  pid: (pid, match = '') => {
    let start = null;
    try { start = fs.readFileSync(`/proc/${pid}/stat`, 'utf8').split(')').pop().trim().split(/\s+/)[19]; } catch {}
    return add('pid', { pid, match, start });
  },
  container: (name) => add('container', { name }),
};
