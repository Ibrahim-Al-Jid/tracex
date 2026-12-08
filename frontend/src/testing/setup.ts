import "@testing-library/jest-dom/vitest";

// jsdom has no top-layer dialogs. Keep their open state observable for form and focus assertions.
if (typeof HTMLDialogElement.prototype.showModal !== "function") {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
}
