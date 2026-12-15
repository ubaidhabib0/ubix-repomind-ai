'use client';

import { useState, useEffect, useRef, type FormEvent } from 'react';
import { ApiError, post, retrySeconds } from '../lib/api';

type Count = { name: string; count: number };
type Repo = { repository: string; description: string; stars: number; forks: number; branch: string; commit: string; files: number; truncated: boolean; languages: Count[]; modules: Count[]; technologies: string[]; paths: string[]; paths_limited: boolean };
type Answer = { mode: string; answer: string; sources: { path: string; url: string }[]; notice?: string; retry_after?: number; retrieval_mode?: string };
type Identity = { enabled: boolean; user: { id: number; login: string } | null };
const suggestions = ['Explain the project architecture.', 'How does the database integration work?', 'How is authentication implemented?'];

export default function Home() {
  const [url, setUrl] = useState('');
  const [repo, setRepo] = useState<Repo | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState('');
  const [module, setModule] = useState('');
  const [question, setQuestion] = useState('');
  const [answeredQuestion, setAnsweredQuestion] = useState('');
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [asking, setAsking] = useState(false);
  const [chatError, setChatError] = useState('');
  const [identity, setIdentity] = useState<Identity>({ enabled: false, user: null });
  const [authError, setAuthError] = useState('');
  const [signingOut, setSigningOut] = useState(false);
  const [needsSignIn, setNeedsSignIn] = useState(false);
  const [analyzeRetryAt, setAnalyzeRetryAt] = useState(0);
  const [chatRetryAt, setChatRetryAt] = useState(0);
  const [now, setNow] = useState(0);
  const request = useRef<{ id: number; controller: AbortController } | null>(null);
  const sequence = useRef(0);
  const analyzeWait = Math.max(0, Math.ceil((analyzeRetryAt - now) / 1000));
  const chatWait = Math.max(0, Math.ceil((chatRetryAt - now) / 1000));

  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/auth/me', { cache: 'no-store', signal: controller.signal })
      .then(async response => { if (!response.ok) throw new Error(); return response.json(); })
      .then((value: Identity) => { if (typeof value.enabled === 'boolean') setIdentity(value); })
      .catch(() => {});
    return () => { controller.abort(); sequence.current += 1; request.current?.controller.abort(); };
  }, []);

  useEffect(() => {
    if (!analyzeRetryAt && !chatRetryAt) return;
    setNow(Date.now());
    const timer = window.setInterval(() => {
      const time = Date.now(); setNow(time);
      if (time >= analyzeRetryAt && time >= chatRetryAt) window.clearInterval(timer);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [analyzeRetryAt, chatRetryAt]);

  function cooldown(seconds: number, kind: 'analyze' | 'chat') {
    if (!seconds) return;
    const time = Date.now(); setNow(time);
    (kind === 'analyze' ? setAnalyzeRetryAt : setChatRetryAt)(time + seconds * 1000);
  }

  async function logout() {
    if (signingOut) return;
    setSigningOut(true); setAuthError('');
    try {
      const response = await fetch('/api/auth/logout', { method: 'POST' });
      if (!response.ok) throw new Error();
      sequence.current += 1;
      request.current?.controller.abort(); request.current = null;
      setBusy(false); setAsking(false);
      setIdentity(value => ({ ...value, user: null })); setNeedsSignIn(true);
    } catch { setAuthError('Sign out did not complete. Please try again.'); }
    finally { setSigningOut(false); }
  }

  async function analyze(event: FormEvent) {
    event.preventDefault();
    if (request.current || analyzeRetryAt > Date.now()) return;
    const repository = url.trim();
    if (!repository) { setError('Enter a public GitHub repository first.'); return; }
    const current = { id: ++sequence.current, controller: new AbortController() };
    request.current = current; setBusy(true); setError('');
    try {
      const result = await post<Repo>('analyze', { repository }, current.controller);
      if (current.id !== sequence.current) return;
      setRepo(result); setAnswer(null); setAnsweredQuestion('');
      setFilter(''); setModule(''); setChatError('');
    } catch (failure) {
      if (current.id !== sequence.current) return;
      setError(failure instanceof Error ? failure.message : 'Analysis failed. Please try again.');
      if (failure instanceof ApiError) cooldown(failure.retryAfter, 'analyze');
    } finally {
      if (current.id === sequence.current) { request.current = null; setBusy(false); }
    }
  }

  async function ask(event: FormEvent) {
    event.preventDefault();
    if (!repo || request.current || chatRetryAt > Date.now()) return;
    const query = question.trim();
    if (query.length < 2) { setChatError('Write a specific question about this repository.'); return; }
    const current = { id: ++sequence.current, controller: new AbortController() };
    request.current = current;
    setAsking(true); setChatError(''); setAnswer(null); setAnsweredQuestion(query);
    try {
      const result = await post<Answer>('chat', { repository: repo.repository, question: query }, current.controller);
      if (current.id !== sequence.current) return;
      setAnswer(result);
      if (result.mode !== 'ai') cooldown(retrySeconds(result.retry_after), 'chat');
    } catch (failure) {
      if (current.id !== sequence.current) return;
      setChatError(failure instanceof Error ? failure.message : 'The question could not be completed.');
      if (failure instanceof ApiError) {
        cooldown(failure.retryAfter, 'chat');
        if (failure.status === 401) { setNeedsSignIn(true); setIdentity(value => ({ ...value, user: null })); }
      }
    } finally {
      if (current.id === sequence.current) { request.current = null; setAsking(false); }
    }
  }

  const paths = repo?.paths.filter(path => (!module || (module === '(root)' ? !path.includes('/') : path.startsWith(module + '/'))) && path.toLowerCase().includes(filter.toLowerCase())) || [];
  return <>
    <header>
      <a className="brand" href="/"><span className="logo">R</span><span>RepoMind<span className="accent"> AI</span><small>BY UBIX</small></span></a>
      <nav aria-label="Main navigation">
        <a className="nav-secondary" href="#workspace">Workspace</a>
        <a className="nav-secondary" href="https://github.com/ubaidhabib0/ubix-repomind-ai">GitHub</a>
        {identity.user ? <button className="outline" disabled={signingOut} onClick={logout}>{signingOut ? 'Signing out…' : 'Sign out (' + identity.user.login + ')'}</button>
          : identity.enabled || needsSignIn ? <a className="outline auth-link" href="/api/auth/login">Sign in with GitHub</a> : <span className="pill">PUBLIC BETA</span>}
      </nav>
    </header>
    {authError && <p className="auth-error error" role="alert">{authError}</p>}
    <main>
      <section className="hero" id="workspace">
        <div className="eyebrow">DEVELOPER INTELLIGENCE / 01</div>
        <h1>Understand any<br /><span className="accent">codebase.</span></h1>
        <p>Explore public GitHub repositories, discover technologies and ask questions grounded in real source files.</p>
        <form className="search" onSubmit={analyze} aria-busy={busy}>
          <label className="sr" htmlFor="repo">Public GitHub repository</label>
          <input id="repo" required maxLength={300} value={url} onChange={event => setUrl(event.target.value)} placeholder="github.com/owner/repository" />
          <button disabled={busy || asking || analyzeWait > 0}>{busy ? 'Analyzing…' : analyzeWait ? 'Try again in ' + analyzeWait + 's' : 'Analyze repository →'}</button>
        </form>
        <div className="examples">Try: {['ubaidhabib0/ubix-repomind-ai', 'pallets/flask', 'fastapi/fastapi'].map(value => <button type="button" key={value} disabled={busy || asking} onClick={() => setUrl(value)}>{value}</button>)}</div>
        {busy && <p className="progress" role="status">Reading repository metadata and its file tree…</p>}
        {error && <p role="alert" className="error">{error}</p>}
        {analyzeWait > 0 && <p className="muted" role="status">You can retry repository analysis in {analyzeWait} seconds.</p>}
      </section>
      {repo ? <section className="workspace">
        <div className="sectionhead"><div><div className="eyebrow">REPOSITORY OVERVIEW</div><h2>{repo.repository}</h2><p>{repo.description}</p></div><a className="outline" href={'https://github.com/' + repo.repository} target="_blank" rel="noreferrer">View on GitHub ↗</a></div>
        <div className="stats">{[['Files', repo.files], ['Stars', repo.stars], ['Forks', repo.forks], ['Branch', repo.branch]].map(([key, value]) => <article key={key}><small>{key}</small><strong>{typeof value === 'number' ? value.toLocaleString() : value}</strong></article>)}</div>
        {repo.truncated && <p role="status" className="error">GitHub returned a partial file tree. Statistics may be incomplete.</p>}
        <div className="columns">
          <article><h3>Language breakdown</h3><p className="muted">By file count, not lines of code</p>{repo.languages.map(language => <div className="language" key={language.name}><div>{language.name}<span>{language.count}</span></div><div className="track"><i style={{ width: (100 * language.count / Math.max(1, repo.files)) + '%' }} /></div></div>)}</article>
          <article><h3>Technology signals</h3><p className="muted">Detected from project manifests</p><div className="tags">{repo.technologies.map(technology => <span key={technology}>{technology}</span>)}{!repo.technologies.length && 'No recognized manifests.'}</div><p className="muted">Commit {repo.commit.slice(0, 12)}</p></article>
        </div>
        <article className="graph"><h3>Repository structure</h3><p className="muted">Select a top-level module to filter files. This shows folder organization.</p><div className="root">{repo.repository}</div><div className="connector" /><div className="nodes">{repo.modules.map(item => <button aria-pressed={module === item.name} key={item.name} onClick={() => setModule(module === item.name ? '' : item.name)}>{item.name}<small>{item.count} files</small></button>)}</div></article>
        <div className="columns">
          <article><h3>File explorer</h3><input aria-label="Filter files" placeholder="Search file paths…" value={filter} onChange={event => setFilter(event.target.value)} />{module && <button className="outline" onClick={() => setModule('')}>Clear module: {module}</button>}<p className="muted">{paths.length} matching paths {repo.paths_limited ? '(showing the first 400 paths)' : ''}</p><div className="files">{paths.map(path => <a key={path} target="_blank" rel="noreferrer" href={'https://github.com/' + repo.repository + '/blob/' + repo.commit + '/' + path.split('/').map(encodeURIComponent).join('/')}>{path} ↗</a>)}</div></article>
          <article className="chat-panel">
            <h3>Ask your codebase</h3>
            <p className="muted">Questions are answered independently. Include the file or feature you mean; answers use selected source excerpts.</p>
            <div className="suggestions" aria-label="Suggested questions">{suggestions.map(value => <button type="button" className="outline" key={value} disabled={asking} onClick={() => setQuestion(value)}>{value}</button>)}</div>
            <form onSubmit={ask} aria-busy={asking}>
              <label className="sr" htmlFor="question">Question about {repo.repository}</label>
              <textarea id="question" required minLength={2} maxLength={1500} value={question} onChange={event => setQuestion(event.target.value)} placeholder="How is authentication implemented?" />
              <button disabled={asking || busy || chatWait > 0}>{asking ? 'Preparing answer…' : chatWait ? 'Try again in ' + chatWait + 's' : 'Ask RepoMind →'}</button>
            </form>
            {asking && <p className="progress" role="status">Retrieving source evidence and requesting an AI answer. This can take up to a minute.</p>}
            {chatError && <p role="alert" className="error">{chatError}</p>}
            {needsSignIn && !identity.user && <p className="signin-notice"><a href="/api/auth/login">Sign in with GitHub</a> to use your authenticated session.</p>}
            {chatWait > 0 && <p className="muted" role="status">You can ask again in {chatWait} seconds. You can still explore the files and analyze another repository.</p>}
            {answer && <div className={'answer ' + (answer.mode === 'ai' ? '' : 'source-fallback')} aria-live="polite">
              <small>{answer.mode === 'ai' ? 'AI ANSWER · CHECK THE SOURCES' : 'SOURCE EVIDENCE · AI ANSWER UNAVAILABLE'}</small>
              <p className="answered-question"><strong>Your question:</strong> {answeredQuestion}</p>
              {answer.notice && !answer.answer.includes(answer.notice) && <p className="notice">{answer.notice}</p>}
              <p>{answer.answer}</p>
              {answer.retrieval_mode && <p className="muted">{answer.retrieval_mode === 'vector_rerank' ? 'Sources ranked by semantic similarity.' : 'Sources selected by file-path matching.'}</p>}
              {answer.sources.length > 0 && <h4>Source files</h4>}
              {answer.sources.map(source => <a key={source.path} href={source.url} target="_blank" rel="noreferrer">{source.path} ↗</a>)}
            </div>}
          </article>
        </div>
      </section> : <section id="about" className="features">{[['01', 'Explore', 'Inspect file trees and language breakdowns.'], ['02', 'Visualize', 'Discover top-level modules with interactive filtering.'], ['03', 'Understand', 'Ask source-grounded questions and follow citations.']].map(([number, title, description]) => <article key={number}><small className="accent">{number} /</small><h3>{title}</h3><p>{description}</p></article>)}</section>}
    </main>
    <footer>UBIX / RepoMind AI <span>Developer intelligence · v0.5</span></footer>
  </>;
}
