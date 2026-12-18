// Files dropped into a chat or onto an agent (9 Dec: "allow people to drop files into the chat or onto an agent to
// start a conversation with that attachment"). dropZone(el, onFiles): while files are dragged over `el` it has the
// class "dropping" (the style sheet shows "Drop to attach"), and letting go gives the files. handFiles / takeFiles:
// files dropped on an agent somewhere else (the Agents screen) wait here, in this tab's memory only, until that
// agent's chat opens and takes them: they are then staged above its message box, not sent, so the person says what
// to do with them first.
const waiting = new Map();                 // agent name -> File[]
export function handFiles(agent, files) { if (agent && files && files.length) waiting.set(agent, [...files]); }
export const filesWaiting = (agent) => (waiting.get(agent) || []).length > 0;
export function takeFiles(agent) { const f = waiting.get(agent) || []; waiting.delete(agent); return f; }

const hasFiles = (e) => !!e.dataTransfer && [...(e.dataTransfer.types || [])].includes('Files');
// Folders and things that are not files (a dragged link or selection) are left out.
export function filesOf(e) {
  const dt = e.dataTransfer || e.clipboardData;
  if (!dt) return [];
  const items = [...(dt.items || [])];
  if (items.length) return items.filter((i) => i.kind === 'file' && !(i.webkitGetAsEntry && i.webkitGetAsEntry() && i.webkitGetAsEntry().isDirectory)).map((i) => i.getAsFile()).filter(Boolean);
  return [...(dt.files || [])];
}
export function dropZone(el, onFiles, { cls = 'dropping' } = {}) {
  let depth = 0;
  const over = (on) => el.classList.toggle(cls, on);
  const enter = (e) => { if (!hasFiles(e)) return; e.preventDefault(); depth += 1; over(true); };
  const move = (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; };
  const leave = (e) => { if (!hasFiles(e)) return; depth = Math.max(0, depth - 1); if (!depth) over(false); };
  const drop = (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault(); e.stopPropagation(); depth = 0; over(false);
    const files = filesOf(e);
    if (files.length) onFiles(files, e);
  };
  el.addEventListener('dragenter', enter); el.addEventListener('dragover', move);
  el.addEventListener('dragleave', leave); el.addEventListener('drop', drop);
  return () => { el.removeEventListener('dragenter', enter); el.removeEventListener('dragover', move); el.removeEventListener('dragleave', leave); el.removeEventListener('drop', drop); over(false); };
}
