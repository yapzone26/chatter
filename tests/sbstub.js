(function () {
  const ME = 'u-me', OTHER = 'u-amira';
  const now = Date.now(), iso = m => new Date(now - m * 60000).toISOString();
  const DB = window.__DB = {
    profiles: [{ id: ME, username: 'tester', display_name: 'Tester', bio: null }, { id: OTHER, username: 'amira', display_name: 'Amira', bio: 'hi' }],
    videos: [
      { id: 1, user_id: OTHER, path: OTHER + '/a.webm', poster: null, caption: 'Funny cat #cats', topic: 'funny', tags: ['#cats'], duration: 4, created_at: iso(5), views: 10, likes_count: 2, comments_count: 2, edits: { texts: [{ t: 'HELLO EDIT', x: 50, y: 30, s: 3, c: '#ffffff', b: 'dark' }], filter: 'warm' }, hidden: false },
      { id: 2, user_id: OTHER, path: OTHER + '/b.webm', poster: null, caption: 'Stock tips', topic: 'stocks', tags: [], duration: 4, created_at: iso(10), views: 3, likes_count: 0, comments_count: 0, edits: null, hidden: false },
      { id: 3, user_id: ME, path: ME + '/c.webm', poster: null, caption: 'My own video', topic: 'food', tags: [], duration: 4, created_at: iso(20), views: 1, likes_count: 0, comments_count: 1, edits: null, hidden: false },
      { id: 4, user_id: OTHER, path: OTHER + '/d.webm', poster: null, caption: 'Dance time', topic: 'dance', tags: [], duration: 4, created_at: iso(30), views: 5, likes_count: 1, comments_count: 0, edits: null, hidden: false }
    ],
    video_comments: [
      { id: 11, video_id: 1, user_id: ME, text: 'So cute', created_at: iso(4), hidden: false },
      { id: 12, video_id: 1, user_id: OTHER, text: 'Thanks @tester', created_at: iso(3), hidden: false },
      { id: 13, video_id: 3, user_id: OTHER, text: 'Looks tasty!', created_at: iso(2), hidden: false },
      { id: 14, video_id: 3, user_id: OTHER, text: 'Second one', created_at: iso(1), hidden: false }
    ],
    video_likes: [], video_reports: [], video_comment_reports: [], follows: []
  };
  let nextId = 100, session = JSON.parse(sessionStorage.getItem('__sess') || 'null');
  const saveS = () => sessionStorage.setItem('__sess', JSON.stringify(session));
  const saved = sessionStorage.getItem('__db'); if (saved) Object.assign(DB, JSON.parse(saved));
  window.addEventListener('beforeunload', () => sessionStorage.setItem('__db', JSON.stringify(DB))); const cbs = [];
  const prof = uid => { const p = DB.profiles.find(x => x.id === uid) || {}; return { username: p.username, display_name: p.display_name }; };
  const shape = (t, r) => { r = Object.assign({}, r); if (t === 'videos') r.profiles = prof(r.user_id); if (t === 'video_comments') r.profiles = prof(r.user_id); return r; };
  window.__calls = [];
  function Q(t) {
    const q = { t, f: [], op: 'select', single: 0, head: false };
    const api = {
      select(s, o) { if (q.op === 'select') { q.cols = s; q.head = !!(o && o.head); q.count = o && o.count; } q.ret = true; return P; },
      eq(c, v) { q.f.push(r => r[c] == v); return P; },
      in(c, a) { q.f.push(r => a.includes(r[c])); return P; },
      order(c, o) { q.ord = [c, !(o && o.ascending === false)]; return P; },
      insert(o) { q.op = 'insert'; q.row = o; return P; },
      update(o) { q.op = 'update'; q.patch = o; return P; },
      delete() { q.op = 'delete'; return P; },
      single() { q.single = 1; return P; }, maybeSingle() { q.single = 2; return P; },
      then(res, rej) { return Promise.resolve(run()).then(res, rej); }
    };
    const P = new Proxy(api, { get(o, k) { if (k in o) return o[k]; return () => P; } });
    function run() {
      window.__calls.push({ t, op: q.op, row: q.row, patch: q.patch });
      const tab = DB[t] || (DB[t] = []);
      if (q.op === 'insert') {
        if (!session) return { data: null, error: { message: 'permission denied' } };
        const r = Object.assign({ id: nextId++, user_id: session.user.id, created_at: new Date().toISOString(), hidden: false, views: 0, likes_count: 0, comments_count: 0 }, q.row);
        if (t === 'follows' || t === 'video_likes') delete r.id;
        tab.push(r); return { data: q.single ? shape(t, r) : [shape(t, r)], error: null };
      }
      let rows = tab.filter(r => q.f.every(f => f(r)));
      if (q.op === 'update') { rows.forEach(r => Object.assign(r, JSON.parse(JSON.stringify(q.patch)))); return { data: null, error: null }; }
      if (q.op === 'delete') { DB[t] = tab.filter(r => !rows.includes(r)); return { data: null, error: null }; }
      if (q.ord) { const [c, asc] = q.ord; rows = rows.slice().sort((a, b) => (a[c] > b[c] ? 1 : -1) * (asc ? 1 : -1)); }
      const data = rows.map(r => shape(t, r));
      if (q.head) return { data: null, count: rows.length, error: null };
      if (q.single) return { data: data[0] || null, error: null };
      return { data, error: null, count: rows.length };
    }
    return P;
  }
  const fire = ev => cbs.forEach(cb => setTimeout(() => cb(ev, session), 0));
  const client = {
    from: t => Q(t),
    rpc: async (n) => n === 'my_profile' ? { data: session ? [{ id: ME, username: 'tester', display_name: 'Tester', is_admin: false, banned: false }] : [], error: null } : { data: null, error: null },
    auth: {
      getSession: async () => ({ data: { session } }),
      onAuthStateChange(cb) { cbs.push(cb); setTimeout(() => cb('INITIAL_SESSION', session), 0); return { data: { subscription: { unsubscribe() {} } } }; },
      signInWithPassword: async () => { session = { user: { id: ME }, access_token: 'tok' }; saveS(); fire('SIGNED_IN'); return { data: { session }, error: null }; },
      signUp: async () => ({ data: { session: null }, error: null }),
      signOut: async () => { session = null; saveS(); fire('SIGNED_OUT'); return { error: null }; }
    },
    storage: { from: () => ({ remove: async () => ({ error: null }) }) },
    channel() { const c = { on: () => c, subscribe: () => c }; return c; }
  };
  window.supabase = { createClient: () => client };
})();
