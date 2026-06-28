// Thin wrappers over Tauri's fs/dialog plugins for project + avatar IO, with a
// browser fallback (download / file-input) so the UI also runs under plain Vite.

import type { Avatar } from './contract';

// Tauri injects this global when running inside the desktop shell.
const isTauri = () => typeof (window as any).__TAURI_INTERNALS__ !== 'undefined';

export async function saveProjectFile(json: string): Promise<void> {
  if (isTauri()) {
    const { save } = await import('@tauri-apps/plugin-dialog');
    const { writeTextFile } = await import('@tauri-apps/plugin-fs');
    const path = await save({ defaultPath: 'design.fitlab.json', filters: [{ name: 'FitLab', extensions: ['json'] }] });
    if (path) await writeTextFile(path, json);
    return;
  }
  downloadText('design.fitlab.json', json);
}

export async function loadProjectFile(): Promise<string | null> {
  if (isTauri()) {
    const { open } = await import('@tauri-apps/plugin-dialog');
    const { readTextFile } = await import('@tauri-apps/plugin-fs');
    const path = await open({ multiple: false, filters: [{ name: 'FitLab', extensions: ['json'] }] });
    if (typeof path === 'string') return readTextFile(path);
    return null;
  }
  return pickTextFile();
}

// Load an avatar. The sidecar's avatar.py produces {verts, faces} JSON; here we
// accept that JSON directly. (Raw scan → avatar conversion runs in the sidecar.)
export async function loadAvatarFile(): Promise<Avatar | null> {
  const txt = isTauri() ? await loadProjectFile() : await pickTextFile();
  if (!txt) return null;
  const d = JSON.parse(txt);
  if (!Array.isArray(d.verts) || !Array.isArray(d.faces)) {
    throw new Error('avatar JSON must have verts[] and faces[] (run sidecar/avatar.py first)');
  }
  return { verts: d.verts, faces: d.faces };
}

// ---- browser fallbacks --------------------------------------------------- //
function downloadText(name: string, text: string) {
  const blob = new Blob([text], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

function pickTextFile(): Promise<string | null> {
  return new Promise((resolve) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.json,application/json';
    input.onchange = () => {
      const file = input.files?.[0];
      if (!file) return resolve(null);
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.readAsText(file);
    };
    input.click();
  });
}
