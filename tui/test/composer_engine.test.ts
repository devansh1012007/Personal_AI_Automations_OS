import { describe, expect, test } from "bun:test";
import { existsSync, writeFileSync } from "node:fs";
import {
  ComposerEngine,
  computeComposerHeight,
  launchExternalEditor,
  sanitizeClipboardPaste,
} from "../src/composer/engine";
import { applyTriggerCompletion, detectTrigger } from "../src/composer/triggers";

describe("ComposerEngine - 1. Multiline text input", () => {
  test("supports insertText, insertNewline, backspace, deleteForward, setText, clear", () => {
    const engine = new ComposerEngine();
    engine.insertText("hello");
    engine.insertNewline();
    engine.insertText("world");
    expect(engine.getValue()).toBe("hello\nworld");
    expect(engine.getCursor()).toBe(11);

    engine.backspace();
    expect(engine.getValue()).toBe("hello\nworl");
    engine.moveLeft();
    engine.deleteForward();
    expect(engine.getValue()).toBe("hello\nwor");

    engine.setText("replaced", 3);
    expect(engine.getValue()).toBe("replaced");
    expect(engine.getCursor()).toBe(3);

    engine.clear();
    expect(engine.getValue()).toBe("");
    expect(engine.getCursor()).toBe(0);
  });
});

describe("ComposerEngine - 2. Auto-resizing", () => {
  test("clamps line counts between minRows and maxRows", () => {
    expect(computeComposerHeight("")).toBe(3);
    expect(computeComposerHeight("one\ntwo")).toBe(3);
    expect(computeComposerHeight("1\n2\n3\n4\n5")).toBe(5);
    expect(computeComposerHeight(Array(20).fill("x").join("\n"))).toBe(12);
    expect(computeComposerHeight("1\n2\n3\n4", 2, 3)).toBe(3);
    expect(computeComposerHeight("abcdefghij", 1, 10, 4)).toBe(3);

    const engine = new ComposerEngine();
    engine.setText("a\nb\nc\nd\ne");
    expect(engine.getHeight()).toBe(5);
  });
});

describe("ComposerEngine - 3. Input history & unsent draft preservation", () => {
  test("navigates history up/down and restores unsent draft", () => {
    const engine = new ComposerEngine();
    engine.pushHistory("first command");
    engine.pushHistory("second command");
    engine.pushHistory("second command"); // duplicate ignored
    expect(engine.getHistory()).toEqual(["first command", "second command"]);

    engine.setText("unsent draft");
    expect(engine.historyUp()).toBe(true);
    expect(engine.getValue()).toBe("second command");

    expect(engine.historyUp()).toBe(true);
    expect(engine.getValue()).toBe("first command");

    expect(engine.historyUp()).toBe(false); // at oldest
    expect(engine.historyDown()).toBe(true);
    expect(engine.getValue()).toBe("second command");

    expect(engine.historyDown()).toBe(true);
    expect(engine.getValue()).toBe("unsent draft");

    expect(engine.historyDown()).toBe(false);
  });
});

describe("ComposerEngine - 4. Cursor navigation", () => {
  test("supports char, line, vertical, and word navigation", () => {
    const engine = new ComposerEngine();
    engine.setText("alpha beta\ngamma\ndelta epsilon");
    engine.moveLineStart();
    expect(engine.getCursor()).toBe(17); // start of "delta epsilon"

    engine.moveLineEnd();
    expect(engine.getCursor()).toBe(30);

    engine.moveWordBackward();
    expect(engine.getCursor()).toBe(23); // "epsilon"
    engine.moveWordBackward();
    expect(engine.getCursor()).toBe(17); // "delta"

    engine.moveWordForward();
    expect(engine.getCursor()).toBe(23);

    engine.moveUp(); // clamps to end of "gamma" (col 5 -> 5)
    expect(engine.getCursor()).toBe(16);

    engine.moveUp(); // "alpha beta" at col 5 -> index 5
    expect(engine.getCursor()).toBe(5);

    engine.moveRight();
    expect(engine.getCursor()).toBe(6);
    engine.moveLeft();
    expect(engine.getCursor()).toBe(5);

    engine.moveDown();
    expect(engine.getCursor()).toBe(16);
  });
});

describe("ComposerEngine - 5. Text selection", () => {
  test("selects ranges, selectAll, replaces selection, and clears", () => {
    const engine = new ComposerEngine();
    engine.setText("hello world", 0);
    engine.startSelection();
    engine.moveWordForward(true);
    expect(engine.getSelectedText()).toBe("hello ");
    expect(engine.getSelection()).toEqual({ start: 0, end: 6 });

    engine.insertText("hi ");
    expect(engine.getValue()).toBe("hi world");
    expect(engine.getSelection()).toBeNull();

    engine.selectAll();
    expect(engine.getSelectedText()).toBe("hi world");
    engine.clearSelection();
    expect(engine.getSelectedText()).toBe("");
  });
});

describe("ComposerEngine - 6. Clipboard paste sanitization", () => {
  test("normalizes line endings and strips ANSI/bracketed paste controls", () => {
    const raw = "\x1b[200~line1\r\nline2\rline3\t\x1b[31mred\x1b[0m\x07\x00!\x1b[201~";
    const cleaned = sanitizeClipboardPaste(raw);
    expect(cleaned).toBe("line1\nline2\nline3\tred!");

    const engine = new ComposerEngine();
    engine.paste(raw);
    expect(engine.getValue()).toBe("line1\nline2\nline3\tred!");
  });
});

describe("ComposerEngine - 7. Vim mode", () => {
  test("supports toggle, normal/insert/visual modes, motions, dd, yy, p, u, ctrl+r", () => {
    const engine = new ComposerEngine();
    expect(engine.vimMode).toBe("off");
    engine.toggleVim();
    expect(engine.vimMode).toBe("normal");

    engine.setText("one two\nthree four\nfive six", 0);

    // Motions: w, b, l, h, j, k, $, 0
    expect(engine.handleVimKey("w")).toBe(true);
    expect(engine.getCursor()).toBe(4);
    expect(engine.handleVimKey("b")).toBe(true);
    expect(engine.getCursor()).toBe(0);
    expect(engine.handleVimKey("l")).toBe(true);
    expect(engine.getCursor()).toBe(1);
    expect(engine.handleVimKey("h")).toBe(true);
    expect(engine.getCursor()).toBe(0);
    expect(engine.handleVimKey("j")).toBe(true);
    expect(engine.getCursor()).toBe(8);
    expect(engine.handleVimKey("k")).toBe(true);
    expect(engine.getCursor()).toBe(0);
    expect(engine.handleVimKey("$")).toBe(true);
    expect(engine.getCursor()).toBe(7);
    expect(engine.handleVimKey("0")).toBe(true);
    expect(engine.getCursor()).toBe(0);

    // Insert / append / Escape
    expect(engine.handleVimKey("i")).toBe(true);
    expect(engine.vimMode).toBe("insert");
    expect(engine.handleVimKey("Escape")).toBe(true);
    expect(engine.vimMode).toBe("normal");

    expect(engine.handleVimKey("a")).toBe(true);
    expect(engine.vimMode).toBe("insert");
    expect(engine.getCursor()).toBe(1);
    expect(engine.handleVimKey("Escape")).toBe(true);

    // yy + p
    expect(engine.handleVimKey("y")).toBe(true);
    expect(engine.handleVimKey("y")).toBe(true);
    expect(engine.handleVimKey("p")).toBe(true);
    expect(engine.getValue()).toBe("one two\none two\nthree four\nfive six");

    // dd
    expect(engine.handleVimKey("d")).toBe(true);
    expect(engine.handleVimKey("d")).toBe(true);
    expect(engine.getValue()).toBe("one two\nthree four\nfive six");

    // u + ctrl+r
    expect(engine.handleVimKey("u")).toBe(true);
    expect(engine.getValue()).toBe("one two\none two\nthree four\nfive six");
    expect(engine.handleVimKey("r", true)).toBe(true);
    expect(engine.getValue()).toBe("one two\nthree four\nfive six");

    // visual mode selection + x
    engine.handleVimKey("0");
    expect(engine.handleVimKey("v")).toBe(true);
    expect(engine.vimMode).toBe("visual");
    engine.handleVimKey("l");
    engine.handleVimKey("l");
    expect(engine.getSelectedText()).toBe("th");
    engine.handleVimKey("x");
    expect(engine.vimMode).toBe("normal");
    expect(engine.getValue()).toBe("one two\nree four\nfive six");
  });
});

describe("ComposerEngine - 8. Undo & redo (bounded stack)", () => {
  test("undoes/redoes edits and caps undo history at 100 snapshots", () => {
    const engine = new ComposerEngine();
    for (let i = 0; i < 120; i++) {
      engine.insertText("a");
    }
    expect(engine.getValue().length).toBe(120);

    let undoCount = 0;
    while (engine.undo()) {
      undoCount++;
    }
    expect(undoCount).toBe(100);
    expect(engine.getValue().length).toBe(20);

    expect(engine.redo()).toBe(true);
    expect(engine.getValue().length).toBe(21);
  });
});

describe("ComposerEngine - 9. External editor", () => {
  test("writes temp file, runs mocked $EDITOR, reads result, and cleans up temp file", () => {
    let capturedPath = "";
    const mockSpawn = ((cmd: string[]) => {
      capturedPath = cmd[cmd.length - 1]!;
      expect(existsSync(capturedPath)).toBe(true);
      writeFileSync(capturedPath, "edited content", "utf8");
      return { exitCode: 0 } as ReturnType<typeof Bun.spawnSync>;
    }) as typeof Bun.spawnSync;

    const engine = new ComposerEngine();
    engine.setText("initial content");
    const result = engine.openExternalEditor(mockSpawn);

    expect(result.ok).toBe(true);
    expect(result.text).toBe("edited content");
    expect(engine.getValue()).toBe("edited content");
    expect(existsSync(capturedPath)).toBe(false);
  });

  test("returns error and cleans up temp file when editor fails", () => {
    let capturedPath = "";
    const mockSpawn = ((cmd: string[]) => {
      capturedPath = cmd[cmd.length - 1]!;
      return { exitCode: 1 } as ReturnType<typeof Bun.spawnSync>;
    }) as typeof Bun.spawnSync;

    const result = launchExternalEditor("keep me", mockSpawn);
    expect(result.ok).toBe(false);
    expect(result.text).toBe("keep me");
    expect(result.error).toContain("1");
    expect(existsSync(capturedPath)).toBe(false);
  });
});

describe("ComposerEngine - 10. Draft preservation", () => {
  test("saves and restores independent drafts per context key", () => {
    const engine = new ComposerEngine();
    engine.setText("draft for thread A", 6);
    engine.saveDraft("thread-a");

    engine.setText("draft for thread B", 10);
    engine.saveDraft("thread-b");

    expect(engine.restoreDraft("thread-a")).toBe(true);
    expect(engine.getValue()).toBe("draft for thread A");
    expect(engine.getCursor()).toBe(6);

    expect(engine.restoreDraft("thread-b")).toBe(true);
    expect(engine.getValue()).toBe("draft for thread B");
    expect(engine.getCursor()).toBe(10);

    expect(engine.restoreDraft("missing")).toBe(false);
  });
});

describe("ComposerEngine - 11. Prompt stashing", () => {
  test("stashes prompts LIFO and restores them", () => {
    const engine = new ComposerEngine();
    expect(engine.stashPush()).toBeNull();

    engine.setText("first stash");
    const s1 = engine.stashPush();
    expect(s1?.text).toBe("first stash");
    expect(engine.getValue()).toBe("");

    engine.setText("second stash");
    const s2 = engine.stashPush();
    expect(s2?.text).toBe("second stash");
    expect(engine.getStashes().length).toBe(2);

    const popped1 = engine.stashPop();
    expect(popped1?.text).toBe("second stash");
    expect(engine.getValue()).toBe("second stash");

    const popped2 = engine.stashPop();
    expect(popped2?.text).toBe("first stash");
    expect(engine.getValue()).toBe("first stash");
    expect(engine.stashPop()).toBeNull();
  });
});

describe("Special Trigger Parser & Completion", () => {
  test("detects !, /, @, $, #, and none accurately", () => {
    expect(detectTrigger("!ls -la", 3)).toEqual({
      kind: "shell",
      query: "ls -la",
      startIndex: 0,
      endIndex: 7,
      rawPrefix: "!",
    });

    expect(detectTrigger("/help", 5)).toEqual({
      kind: "slash",
      query: "help",
      startIndex: 0,
      endIndex: 5,
      rawPrefix: "/",
    });

    // Slash not at first token should be none
    expect(detectTrigger("run /help", 9).kind).toBe("none");

    expect(detectTrigger("open @src/ap", 12)).toEqual({
      kind: "file",
      query: "src/ap",
      startIndex: 5,
      endIndex: 12,
      rawPrefix: "@",
    });

    expect(detectTrigger("use $rev", 8)).toEqual({
      kind: "skill",
      query: "rev",
      startIndex: 4,
      endIndex: 8,
      rawPrefix: "$",
    });

    expect(detectTrigger("ref #note-1", 11)).toEqual({
      kind: "note",
      query: "note-1",
      startIndex: 4,
      endIndex: 11,
      rawPrefix: "#",
    });

    expect(detectTrigger("plain text", 5).kind).toBe("none");
  });

  test("applies trigger completions with or without prefix", () => {
    const fileTrig = detectTrigger("open @ap", 8);
    expect(applyTriggerCompletion("open @ap", fileTrig, "src/app.ts")).toEqual({
      text: "open @src/app.ts ",
      cursor: 17,
    });

    const slashTrig = detectTrigger("/he", 3);
    expect(applyTriggerCompletion("/he", slashTrig, "/help")).toEqual({
      text: "/help ",
      cursor: 6,
    });

    const midText = "use $rev please";
    const midTrig = detectTrigger(midText, 8);
    expect(applyTriggerCompletion(midText, midTrig, "review")).toEqual({
      text: "use $review please",
      cursor: 11,
    });
  });
});
