/**
 * 장윤이 게임 모음 — 루트 목록 페이지 스크립트
 *
 * 책임:
 *  1. games.json / menu.json 로드 (fetch 실패 대비 에러 표시)
 *  2. 게임 타일 그리드 렌더링
 *  3. 사이드바 메뉴 렌더링
 *
 * 모든 HTML은 document.createElement로 생성해 XSS를 원천 차단한다.
 */

(function () {
  'use strict';

  const ROOT = {
    grid: document.getElementById('gameGrid'),
    count: document.getElementById('gameCount'),
    sidebar: document.getElementById('sidebarNav'),
    menuPanel: document.getElementById('gameMenu'),
    menuToggle: document.getElementById('menuToggle'),
  };

  function setMenuOpen(open) {
    ROOT.menuPanel.classList.toggle('is-open', open);
    ROOT.menuToggle.setAttribute('aria-expanded', String(open));
    ROOT.menuToggle.textContent = open ? '✕ 메뉴 닫기' : '☰ 게임 메뉴';
  }

  ROOT.menuToggle.addEventListener('click', () => {
    setMenuOpen(ROOT.menuToggle.getAttribute('aria-expanded') !== 'true');
  });
  ROOT.sidebar.addEventListener('click', event => {
    if (event.target.closest('a')) setMenuOpen(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && ROOT.menuToggle.getAttribute('aria-expanded') === 'true') {
      setMenuOpen(false);
      ROOT.menuToggle.focus();
    }
  });

  /** 안전한 JSON fetch — 실패 시 null 반환 */
  async function loadJSON(path) {
    try {
      const res = await fetch(path, { cache: 'no-cache' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return await res.json();
    } catch (err) {
      console.warn(`[games] Failed to load ${path}:`, err);
      return null;
    }
  }

  /** 게임 타일 생성 */
  function createGameTile(game) {
    const tile = document.createElement('a');
    tile.className = 'game-tile';
    tile.href = game.path || '#';
    tile.setAttribute('role', 'listitem');
    tile.setAttribute('aria-label', `${game.title_ko || game.title || '게임'} 플레이`);
    // 외부 링크면 새 탭
    if (/^https?:\/\//.test(game.path)) {
      tile.target = '_blank';
      tile.rel = 'noopener noreferrer';
    }

    const thumb = document.createElement('div');
    thumb.className = 'game-thumbnail';
    if (game.thumbnail) {
      const picture = element('img');
      picture.src = game.thumbnail;
      picture.loading = game.spotlight ? 'eager' : 'lazy';
      picture.alt = '';
      thumb.append(picture);
    } else {
      thumb.classList.add('no-thumb');
      thumb.textContent = (game.title_ko || game.title || '?').charAt(0);
    }

    const info = document.createElement('div');
    info.className = 'game-info';

    const title = document.createElement('h3');
    title.className = 'game-title';
    title.textContent = game.title_ko || game.title || 'Untitled';

    const desc = document.createElement('p');
    desc.className = 'game-description';
    desc.textContent = game.description || '';

    if (game.spotlight) {
      tile.classList.add('highlight');
      info.append(element('span','type-label',game.category + (game.collections.includes('family') ? ' · PC 2인' : '')));
    }
    info.appendChild(title);
    info.appendChild(desc);
    tile.appendChild(thumb);
    tile.appendChild(info);

    // 외부 링크 표시
    if (/^https?:\/\//.test(game.path)) {
      const badge = document.createElement('span');
      badge.className = 'external-badge';
      badge.textContent = '↗';
      badge.setAttribute('aria-label', '외부 링크');
      tile.appendChild(badge);
    }

    return tile;
  }

  /** 빈 상태 렌더링 */
  function renderEmpty(grid, message) {
    grid.innerHTML = '';
    const empty = document.createElement('p');
    empty.className = 'empty';
    empty.textContent = message;
    grid.appendChild(empty);
  }

  /** 게임 그리드 렌더링 */
  function renderGames(games) {
    const grid = ROOT.grid;
    grid.innerHTML = '';
    if (!games || games.length === 0) {
      renderEmpty(grid, '등록된 게임이 없습니다.');
      ROOT.count.textContent = '';
      return;
    }
    games.forEach(g => grid.appendChild(createGameTile(g)));
    ROOT.count.textContent = `총 ${games.length}개 게임`;
  }

  /** 사이드바 렌더링 */
  function renderSidebar(menu) {
    const nav = ROOT.sidebar;
    nav.innerHTML = '';
    if (!Array.isArray(menu) || menu.length === 0) return;

    menu.forEach(section => {
      const wrap = document.createElement('details');
      wrap.open = section.id === '3d';
      wrap.className = 'menu-section';
      if (section.label) {
        const h = document.createElement('summary');
        h.className = 'menu-section-title';
        h.textContent = section.label + ' · ' + section.items.length;
        wrap.appendChild(h);
      }
      const ul = document.createElement('ul');
      ul.className = 'menu-items';
      (section.items || []).forEach(item => {
        const li = document.createElement('li');
        const a = document.createElement('a');
        a.href = item.path || '#';
        a.textContent = item.label || item.title || item.id || '';
        if (/^https?:\/\//.test(item.path)) {
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
        }
        li.appendChild(a);
        ul.appendChild(li);
      });
      wrap.appendChild(ul);
      nav.appendChild(wrap);
    });
  }

  const element = (tag, cls, label) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (label) el.textContent = label;
    return el;
  };

  function showArcade(games, menu) {
    const sections = new Map((menu || []).map(s => [s.id, new Set(s.items.map(g => g.id))]));
    const title = document.querySelector('.content-title');
    title.textContent = '장윤이 게임 놀이터';
    const header = title.parentElement;
    const search = element('input', 'arcade-search');
    search.type = 'search';
    search.placeholder = '게임 이름 찾기';
    search.setAttribute('aria-label', search.placeholder);
    header.append(search);
    const picks = games.filter(g => g.spotlight);
    const feature = element('section','feature');
    feature.setAttribute('aria-label', '추천 게임');
    const art = element('div','feature-art');
    const detail = element('div','feature-body');
    const eyebrow = element('span','feature-label');
    const name = element('h2');
    const desc = element('p');
    const play = element('a','feature-play','바로 플레이');
    detail.append(eyebrow,name,desc,play);
    const pager = element('div','feature-pager');
    const current = element('span');
    const prev = element('button',null,'‹');
    const next = element('button',null,'›');
    prev.setAttribute('aria-label','이전 추천 게임');
    next.setAttribute('aria-label','다음 추천 게임');
    pager.append(prev,current,next);
    feature.append(art,detail,pager);
    let index = 0;
    function spotlight(n) {
      if (!picks.length) return;
      index = (n+picks.length)%picks.length;
      const g = picks[index];
      art.classList.toggle('drive', g.id === 'apex-drive');
      art.style.backgroundImage = g.id === 'apex-drive' ? '' : 'url("'+encodeURI(g.thumbnail)+'")';
      eyebrow.textContent = g.category + (g.collections?.includes('family')?'    /    PC 2인 가능':'');
      name.textContent = g.title_ko;
      desc.textContent = g.description;
      play.href = g.path;
      play.setAttribute('aria-label',g.title_ko+' 바로 플레이');
      current.textContent = (index+1)+' / '+picks.length;
    }
    prev.onclick=()=>spotlight(index-1);
    next.onclick=()=>spotlight(index+1);
    spotlight(0);
    const filters = element('nav','arcade-filters');
    filters.setAttribute('aria-label','게임 분류');
    const listTitle = element('h2','results-title');
    const groups = {all:'전체', '3d':'3D 게임',family:'아빠랑 함께',kids:'어린이 추천',study:'공부 놀이터',puzzle:'퍼즐',typing:'타이핑'};
    const has = (g,id) => id==='all' || sections.get(id)?.has(g.id) || g.collections?.includes(id)
      || (id==='study' && (g.grade==='초1'||g.learning_goal));
    ROOT.grid.before(feature,filters,listTitle);
    // Build overlapping collections here so menu.json keeps one canonical row per game.
    renderSidebar(Object.entries(groups).filter(([id]) => id !== 'all').map(([id,label]) => ({
      id,label,items:games.filter(g => has(g,id)).map(g=>({path:g.path,title:g.title_ko}))
    })));
    const view = new URL(location).searchParams.get('group');
    let selected = Object.hasOwn(groups,view) ? view : 'all';
    function refresh() {
      const keyword = search.value.toLowerCase().replace(/\s+/g,'');
      const results = games.filter(g => has(g,selected) && [g.title_ko,g.title,g.id].join(' ').toLowerCase().replace(/\s+/g,'').includes(keyword));
      filters.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.group===selected)));
      feature.hidden = selected!=='all'||!!keyword||!picks.length;
      listTitle.textContent = (keyword?'검색 결과':selected==='all'?'전체 게임':groups[selected])+' · '+results.length;
      renderGames(results);
      ROOT.count.textContent = '총 '+games.length+'개';
      if (!results.length) renderEmpty(ROOT.grid,'맞는 게임이 없어요. 다른 이름이나 분류로 찾아보세요.');
    }
    Object.entries(groups).forEach(([id,label])=>{
      const b=element('button',null,label);
      b.dataset.group=id;
      b.onclick=()=>{
        selected=id;
        const url=new URL(location);
        if(id==='all')url.searchParams.delete('group');
        else url.searchParams.set('group',id);
        history.replaceState(null,'',url);
        refresh();
      };
      filters.append(b);
    });
    search.addEventListener('input',refresh);
    refresh();
  }


  /** 부팅 */
  async function boot() {
    const [games, menu] = await Promise.all([
      loadJSON('games.json'),
      loadJSON('menu.json')
    ]);
    if (games?.length) showArcade(games,menu);
    else renderGames(games);
    if (!games?.length) renderSidebar(menu);
  }

  // 페이지 로드 시 실행
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
