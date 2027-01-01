import { describe, expect, test } from "bun:test";
import { createSignal } from "solid-js";
import { testRender } from "@opentui/solid";
import { ControlPlaneClient } from "../src/bridge/client";
import type {
  DiffFileEntry,
  DiffHunk,
  GitDiffSnapshot,
  GitRevertFileResponse,
} from "../src/bridge/types";
import { parseSlashInput, searchCommands } from "../src/commands/registry";
import {
  buildSplitRows,
  classifySyntaxTint,
  filterDiffFiles,
  formatVisibleWhitespace,
  summarizeDiffChanges,
} from "../src/utils/diff_format";
import { DiffViewerView } from "../src/views/DiffViewerView";
import { App } from "../src/App";

function findTextCoords(
  frame: string,
  needle: string,
): { x: number; y: number } {
  const lines = frame.split("\n");
  for (let y = 0; y < lines.length; y += 1) {
    const x = lines[y]!.indexOf(needle);
    if (x >= 0) {
      return { x: x + Math.floor(needle.length / 2), y };
    }
  }
  throw new Error(`Could not find "${needle}" in frame:\n${frame}`);
}

const SAMPLE_HUNK_1: DiffHunk = {
  header: "@@ -1,4 +1,5 @@ export function greet",
  old_start: 1,
  old_count: 4,
  new_start: 1,
  new_count: 5,
  lines: [
    { kind: "context", old_line: 1, new_line: 1, text: "export function greet(name: string) {" },
    { kind: "del", old_line: 2, new_line: null, text: "  return 'hi ' + name;" },
    { kind: "add", old_line: null, new_line: 2, text: "  // Use greeting helper" },
    { kind: "add", old_line: null, new_line: 3, text: "  return `hello ${name}`;" },
    { kind: "context", old_line: 3, new_line: 4, text: "}" },
  ],
};

const SAMPLE_HUNK_2: DiffHunk = {
  header: "@@ -10,3 +11,3 @@ export function bye",
  old_start: 10,
  old_count: 3,
  new_start: 11,
  new_count: 3,
  lines: [
    { kind: "context", old_line: 10, new_line: 11, text: "export function bye() {" },
    { kind: "del", old_line: 11, new_line: null, text: "  return 'cya';" },
    { kind: "add", old_line: null, new_line: 12, text: "  return 'goodbye';" },
    { kind: "context", old_line: 12, new_line: 13, text: "}" },
  ],
};

const SAMPLE_FILES: DiffFileEntry[] = [
  {
    path: "src/greet.ts",
    status: "M",
    staged: false,
    unstaged: true,
    additions: 3,
    deletions: 2,
    hunks: [SAMPLE_HUNK_1, SAMPLE_HUNK_2],
  },
  {
    path: "src/new_helper.ts",
    status: "A",
    staged: true,
    unstaged: false,
    additions: 4,
    deletions: 0,
    hunks: [
      {
        header: "@@ -0,0 +1,2 @@",
        old_start: 0,
        old_count: 0,
        new_start: 1,
        new_count: 2,
        lines: [
          { kind: "add", old_line: null, new_line: 1, text: "export const VERSION = '1.0';" },
          { kind: "add", old_line: null, new_line: 2, text: "export const READY = true;" },
        ],
      },
    ],
  },
];

const SAMPLE_SNAPSHOT: GitDiffSnapshot = {
  branch: "feat/wave7-diff-viewer",
  base_branch: "main",
  scope: "all",
  total_files: 2,
  total_additions: 7,
  total_deletions: 2,
  files: SAMPLE_FILES,
  generated_at: "2027-01-01T10:00:00Z",
};

describe("diff_format utilities", () => {
  test("buildSplitRows pairs consecutive del/add runs and duplicates context", () => {
    const rows = buildSplitRows(SAMPLE_HUNK_1);
    expect(rows).toHaveLength(4);
    expect(rows[0]!.left?.kind).toBe("context");
    expect(rows[0]!.right?.kind).toBe("context");
    expect(rows[1]!.left?.kind).toBe("del");
    expect(rows[1]!.right?.kind).toBe("add");
    expect(rows[2]!.left).toBeNull();
    expect(rows[2]!.right?.kind).toBe("add");
    expect(rows[3]!.left?.kind).toBe("context");
    expect(rows[3]!.right?.kind).toBe("context");
  });

  test("classifySyntaxTint classifies comment, keyword, string, and plain lines", () => {
    expect(classifySyntaxTint("  // a comment")).toBe("comment");
    expect(classifySyntaxTint("# python comment")).toBe("comment");
    expect(classifySyntaxTint("export const x = 1;")).toBe("keyword");
    expect(classifySyntaxTint("  'hello world'")).toBe("string");
    expect(classifySyntaxTint("fooBarBaz")).toBe("plain");
    expect(classifySyntaxTint("   ")).toBe("plain");
  });

  test("formatVisibleWhitespace toggles spaces and tabs", () => {
    expect(formatVisibleWhitespace("a b\tc", false)).toBe("a b\tc");
    expect(formatVisibleWhitespace("a b\tc", true)).toBe("a·b→·c");
  });

  test("filterDiffFiles filters by tab, reviewed set, and query", () => {
    const reviewed = new Set(["src/greet.ts"]);
    expect(filterDiffFiles(SAMPLE_FILES, "all", reviewed, "")).toHaveLength(2);
    expect(filterDiffFiles(SAMPLE_FILES, "unstaged", reviewed, "").map((f) => f.path)).toEqual([
      "src/greet.ts",
    ]);
    expect(filterDiffFiles(SAMPLE_FILES, "staged", reviewed, "").map((f) => f.path)).toEqual([
      "src/new_helper.ts",
    ]);
    expect(filterDiffFiles(SAMPLE_FILES, "unreviewed", reviewed, "").map((f) => f.path)).toEqual([
      "src/new_helper.ts",
    ]);
    expect(filterDiffFiles(SAMPLE_FILES, "all", reviewed, "helper").map((f) => f.path)).toEqual([
      "src/new_helper.ts",
    ]);
  });

  test("summarizeDiffChanges counts statuses, reviewed progress, and deltas", () => {
    const files: DiffFileEntry[] = [
      ...SAMPLE_FILES,
      { path: "old.ts", status: "D", staged: false, unstaged: true, additions: 0, deletions: 5, hunks: [] },
      { path: "tmp.log", status: "?", staged: false, unstaged: true, additions: 2, deletions: 0, hunks: [] },
    ];
    const summary = summarizeDiffChanges(files, new Set(["src/greet.ts", "old.ts"]));
    expect(summary).toEqual({
      created: 1,
      modified: 1,
      removed: 1,
      untracked: 1,
      reviewedCount: 2,
      totalFiles: 4,
      totalAdditions: 9,
      totalDeletions: 7,
    });
  });
});

describe("DiffViewerView component", () => {
  test("toggles unified/split with 'v', navigates hunks with 'n'/'p', and marks reviewed with 'm'", async () => {
    const [reviewed, setReviewed] = createSignal<ReadonlySet<string>>(new Set());
    const toggledPaths: string[] = [];

    const setup = await testRender(
      () => (
        <DiffViewerView
          snapshot={SAMPLE_SNAPSHOT}
          activeScope="all"
          reviewedPaths={reviewed()}
          width={120}
          onChangeScope={() => {}}
          onRefresh={() => {}}
          onToggleReviewed={(path) => {
            toggledPaths.push(path);
            setReviewed((prev) => {
              const next = new Set(prev);
              if (next.has(path)) next.delete(path);
              else next.add(path);
              return next;
            });
          }}
          onRevertFile={() => {}}
          onBack={() => {}}
        />
      ),
      { width: 120, height: 34 },
    );

    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();
      expect(frame).toContain("[UNIFIED]");
      expect(frame).toContain("Hunk 1/2");
      expect(frame).toContain("0/2 REVIEWED");
      expect(frame).toContain("PENDING REVIEW");

      // Navigate hunk next / prev
      setup.mockInput.pressKey("n");
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("Hunk 2/2");

      setup.mockInput.pressKey("p");
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("Hunk 1/2");

      // Toggle unified -> split
      setup.mockInput.pressKey("v");
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("│");

      // Mark first file reviewed, then move down and mark second file reviewed
      setup.mockInput.pressKey("m");
      await setup.renderOnce();
      expect(toggledPaths).toEqual(["src/greet.ts"]);
      frame = setup.captureCharFrame();
      expect(frame).toContain("1/2 REVIEWED");

      setup.mockInput.pressKey("j");
      await setup.renderOnce();
      setup.mockInput.pressKey("m");
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("2/2 REVIEWED");
      expect(frame).toContain("ALL REVIEWED");
    } finally {
      await setup.dispose();
    }
  });

  test("safe two-step revert confirm: 'x' -> Esc cancels safely, clicking [Confirm Revert] invokes onRevertFile", async () => {
    const reverted: string[] = [];
    const setup = await testRender(
      () => (
        <DiffViewerView
          snapshot={SAMPLE_SNAPSHOT}
          activeScope="all"
          reviewedPaths={new Set()}
          width={120}
          onChangeScope={() => {}}
          onRefresh={() => {}}
          onToggleReviewed={() => {}}
          onRevertFile={async (path) => {
            reverted.push(path);
          }}
          onBack={() => {}}
        />
      ),
      { width: 120, height: 34 },
    );

    try {
      await setup.renderOnce();
      setup.mockInput.pressKey("x");
      await setup.renderOnce();
      let frame = setup.captureCharFrame();
      expect(frame).toContain("[Confirm Revert]");

      // Esc cancels safely without reverting
      setup.mockInput.pressEscape();
      await new Promise((r) => setTimeout(r, 60));
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).not.toContain("[Confirm Revert]");
      expect(reverted).toEqual([]);

      // Re-open confirm and click [Confirm Revert]
      setup.mockInput.pressKey("x");
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      const coords = findTextCoords(frame, "[Confirm Revert]");
      await setup.mockMouse.click(coords.x, coords.y);
      await new Promise((r) => setTimeout(r, 20));
      await setup.renderOnce();
      expect(reverted).toEqual(["src/greet.ts"]);
    } finally {
      await setup.dispose();
    }
  });

  test("sanitizes ANSI escape sequences and renders compact <100 col layout", async () => {
    const dirtySnapshot: GitDiffSnapshot = {
      branch: "feat/\x1b[31mred-branch\x1b[0m",
      scope: "all",
      total_files: 1,
      total_additions: 1,
      total_deletions: 0,
      generated_at: "2027-01-01T10:00:00Z",
      files: [
        {
          path: "src/\x1b[32mdirty.ts\x1b[0m",
          status: "M",
          staged: false,
          unstaged: true,
          additions: 1,
          deletions: 0,
          hunks: [
            {
              header: "@@ -1,1 +1,1 @@",
              old_start: 1,
              old_count: 1,
              new_start: 1,
              new_count: 1,
              lines: [
                { kind: "add", old_line: null, new_line: 1, text: "const s = '\x1b[31mboom\x1b[0m';" },
              ],
            },
          ],
        },
      ],
    };

    const setup = await testRender(
      () => (
        <DiffViewerView
          snapshot={dirtySnapshot}
          activeScope="all"
          reviewedPaths={new Set()}
          width={80}
          onChangeScope={() => {}}
          onRefresh={() => {}}
          onToggleReviewed={() => {}}
          onRevertFile={() => {}}
          onBack={() => {}}
        />
      ),
      { width: 80, height: 28 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("[UNIFIED]");
      expect(frame).toContain("PENDING REVIEW");
      expect(frame).not.toContain("\x1b[31m");
      expect(frame).not.toContain("\x1b[32m");
      expect(frame).toContain("dirty.ts");
      expect(frame).toContain("boom");
    } finally {
      await setup.dispose();
    }
  });
});

describe("Wave 7C bridge, registry, and App integration", () => {
  test("slash registry includes /diff and /changes alias", () => {
    const parsed = parseSlashInput("/diff staged main");
    expect(parsed.matchedDef?.name).toBe("/diff");
    expect(parsed.matchedDef?.category).toBe("control_plane");
    expect(parsed.args).toEqual(["staged", "main"]);

    const alias = parseSlashInput("/changes");
    expect(alias.matchedDef?.name).toBe("/diff");

    expect(searchCommands("diff").some((c) => c.name === "/diff")).toBe(true);
  });

  test("ControlPlaneClient.getGitDiff and revertGitFile issue expected HTTP requests", async () => {
    const calls: Array<{ url: string; method: string; body?: string }> = [];
    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:9999",
      token: "test-token",
      fetchImpl: (async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        calls.push({
          url,
          method: init?.method ?? "GET",
          body: typeof init?.body === "string" ? init.body : undefined,
        });
        if (url.includes("/git/diff")) {
          return new Response(JSON.stringify(SAMPLE_SNAPSHOT), { status: 200 });
        }
        const resp: GitRevertFileResponse = {
          path: "src/greet.ts",
          reverted: true,
          message: "Reverted src/greet.ts",
        };
        return new Response(JSON.stringify(resp), { status: 200 });
      }) as typeof fetch,
    });

    const snap = await client.getGitDiff("staged", "main");
    expect(snap.total_files).toBe(2);
    expect(calls[0]!.method).toBe("GET");
    expect(calls[0]!.url).toBe("http://127.0.0.1:9999/git/diff?scope=staged&base_branch=main");

    const rev = await client.revertGitFile("src/greet.ts");
    expect(rev.reverted).toBe(true);
    expect(calls[1]!.method).toBe("POST");
    expect(calls[1]!.url).toBe("http://127.0.0.1:9999/git/revert-file");
    expect(JSON.parse(calls[1]!.body!)).toEqual({ path: "src/greet.ts" });
  });

  test("App opens DiffViewerView via /diff in command palette without clearing composer draft or attachments", async () => {
    const fetchedUrls: string[] = [];
    const mockClient = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:9999",
      token: "test-token",
      wsFactory: () =>
        ({
          addEventListener: () => {},
          close: () => {},
        }) as unknown as WebSocket,
      fetchImpl: (async (input: RequestInfo | URL) => {
        const url = String(input);
        fetchedUrls.push(url);
        if (url.includes("/git/diff")) {
          return new Response(JSON.stringify(SAMPLE_SNAPSHOT), { status: 200 });
        }
        if (url.includes("/control-plane/status")) {
          return new Response(
            JSON.stringify({
              app_name: "PAA",
              version: "4.2.0",
              connection_status: "connected",
              project_name: "repo",
              repo_root: "/repo",
              git_branch: "feat/wave7-diff-viewer",
              active_model: "echo",
              active_provider: "echo",
              active_agent: "News AI",
              permission_policy: "ASK",
              context_tokens_used: 0,
              context_tokens_limit: 0,
              pending_gates_count: 0,
              active_tasks_count: 0,
            }),
            { status: 200 },
          );
        }
        if (url.includes("/control-plane/dashboard")) {
          return new Response(JSON.stringify({ tasks: [] }), { status: 200 });
        }
        return new Response(JSON.stringify({}), { status: 200 });
      }) as typeof fetch,
    });

    const setup = await testRender(
      () => (
        <App
          client={mockClient}
          initialState={{
            attachments: [
              { id: "att-1", label: "notes.md", path: "notes.md", kind: "file" },
            ],
          }}
        />
      ),
      { width: 120, height: 36 },
    );

    try {
      await setup.renderOnce();
      // Type a draft into the composer
      await setup.mockInput.typeText("keep this draft");
      await setup.renderOnce();
      expect(setup.captureCharFrame()).toContain("keep this draft");
      expect(setup.captureCharFrame()).toContain("notes.md");

      // Open command palette with Ctrl+K and execute /diff
      setup.mockInput.pressKey("k", { ctrl: true });
      await setup.renderOnce();
      await setup.mockInput.typeText("/diff");
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await new Promise((r) => setTimeout(r, 40));
      await setup.renderOnce();

      const frame = setup.captureCharFrame();
      expect(frame).toContain("Diff Review");
      expect(frame).toContain("[UNIFIED]");
      expect(frame).toContain("src/greet.ts");
      expect(frame).toContain("keep this draft");
      expect(frame).toContain("notes.md");
      expect(fetchedUrls.some((u) => u.includes("/git/diff?scope=all"))).toBe(true);

      // Esc returns to News AI while still preserving draft and attachment
      setup.mockInput.pressEscape();
      await new Promise((r) => setTimeout(r, 60));
      await setup.renderOnce();
      const backFrame = setup.captureCharFrame();
      expect(backFrame).not.toContain("[UNIFIED]");
      expect(backFrame).toContain("keep this draft");
      expect(backFrame).toContain("notes.md");
    } finally {
      await setup.dispose();
    }
  });
});
