import { copyOldStorage } from "./storage";

describe("copyOldStorage", () => {
  beforeEach(() => localStorage.clear());

  it("moves vtrade.* keys to evo.* once", () => {
    localStorage.setItem("vtrade.tree.routes", '{"Xithricite":true}');
    localStorage.setItem("other", "x");
    expect(copyOldStorage()).toBe(1);
    expect(localStorage.getItem("evo.tree.routes")).toBe('{"Xithricite":true}');
    expect(localStorage.getItem("vtrade.tree.routes")).toBeNull();
    expect(localStorage.getItem("other")).toBe("x");
    expect(copyOldStorage()).toBe(0);
  });

  it("keeps a value already saved under the new name", () => {
    localStorage.setItem("vtrade.tree.stock", '{"a":true}');
    localStorage.setItem("evo.tree.stock", '{"b":true}');
    expect(copyOldStorage()).toBe(0);
    expect(localStorage.getItem("evo.tree.stock")).toBe('{"b":true}');
    expect(localStorage.getItem("vtrade.tree.stock")).toBeNull();
  });
});
