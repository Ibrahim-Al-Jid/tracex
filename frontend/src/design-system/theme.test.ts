import { applyTheme, readTheme, startTheme } from "./theme";

describe("the appearance choice", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.removeAttribute("data-theme");
  });

  it("starts from whatever the machine asks for", () => {
    expect(readTheme()).toBe("system");
  });

  it("writes the choice to the document, which is what the tokens read", () => {
    applyTheme("light");
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    applyTheme("dark");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
  });

  it("takes the attribute off for system, so the media query decides again", () => {
    applyTheme("dark");
    applyTheme("system");
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
  });

  it("remembers the choice for this device", () => {
    applyTheme("light");
    expect(readTheme()).toBe("light");
    expect(localStorage.getItem("tracex-theme")).toBe("light");
  });

  it("ignores a stored value it does not know", () => {
    localStorage.setItem("tracex-theme", "solarized");
    expect(readTheme()).toBe("system");
  });

  it("applies the stored choice at startup", () => {
    localStorage.setItem("tracex-theme", "dark");
    startTheme();
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
  });
});
