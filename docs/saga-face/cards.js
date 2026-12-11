// One card per proposal: the robot's face now beside the proposal, playing the same scene, and a decision.
(function (Saga) {
  "use strict";
  const KEY = "saga-face-decisions";
  const CHOICES = [["approve", "Approve"], ["reject", "Reject"], ["", "Undecided"]];
  const decisions = JSON.parse(localStorage.getItem(KEY) || "{}");
  const listeners = [];

  Saga.approved = () => Saga.PROPOSALS.filter((p) => decisions[p.id] === "approve").map((p) => p.id);
  Saga.onDecision = (listener) => listeners.push(listener);

  const el = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };

  function scene(art, demo) {
    return { art, demo, face: null, applied: 0, last: Infinity };
  }

  // Plays the demo's steps on a loop, each loop from a fresh face.
  function frame(s, now) {
    const { steps, loop, speed = 1 } = s.demo;
    const t = (now * speed) % loop;
    if (t < s.last) {
      s.face = new Saga.Face(s.art, steps[0][1], -(s.demo.rested || 0));
      s.applied = 1;
    }
    s.last = t;
    for (; s.applied < steps.length && steps[s.applied][0] <= t; s.applied++) s.face.setEmotion(steps[s.applied][1], steps[s.applied][0]);
    return s.face.render(t);
  }

  function summary() {
    const by = (choice) => Saga.PROPOSALS.filter((p) => (decisions[p.id] || "") === choice).map((p) => `${p.number} ${p.title}`);
    const lines = [["Approve", by("approve")], ["Reject", by("reject")], ["Undecided", by("")]];
    return "Saga face proposals\n" + lines.filter(([, items]) => items.length).map(([label, items]) => `${label}: ${items.join("; ")}`).join("\n");
  }

  Saga.buildCards = function (root, summaryBox) {
    const cards = [];
    const refresh = () => {
      summaryBox.value = summary();
      for (const listener of listeners) listener();
    };
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) cards.find((c) => c.node === entry.target).visible = entry.isIntersecting;
    });
    for (const p of Saga.PROPOSALS) {
      const crop = p.demo.crop, zoom = p.demo.zoom || 2;
      const now = el("canvas"), next = el("canvas");
      const choice = el("div", { className: "choice" });
      for (const [value, label] of CHOICES) {
        const input = el("input", { type: "radio", name: `choice-${p.id}`, value, checked: (decisions[p.id] || "") === value });
        input.addEventListener("change", () => {
          decisions[p.id] = value;
          localStorage.setItem(KEY, JSON.stringify(decisions));
          node.dataset.choice = value;
          refresh();
        });
        choice.append(el("label", {}, input, " " + label));
      }
      const speed = p.demo.speed ? el("span", { className: "note", textContent: ` · ${p.demo.speed}x speed` }) : "";
      const node = el("article", { className: "card", id: p.id },
        el("h3", {}, el("span", { className: "num", textContent: p.number }), " " + p.title),
        el("p", { textContent: p.why }),
        el("div", { className: "pair" },
          el("figure", {}, now, el("figcaption", {}, "On the robot", speed)),
          el("figure", {}, next, el("figcaption", {}, "Proposed", speed))),
        choice);
      node.dataset.choice = decisions[p.id] || "";
      root.append(node);
      observer.observe(node);
      cards.push({
        node, visible: false,
        scenes: [[scene(Saga.firmwareArt(), p.demo), new Saga.View(now, crop, zoom)], [scene(Saga.artWith([p.id]), p.demo), new Saga.View(next, crop, zoom)]],
      });
    }
    refresh();
    return (now) => {
      for (const card of cards) if (card.visible) for (const [s, view] of card.scenes) view.show(frame(s, now));
    };
  };
})((globalThis.Saga = globalThis.Saga || {}));
