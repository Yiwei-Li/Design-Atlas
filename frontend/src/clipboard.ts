const imageExtensions = new Map([
  ["image/png", "png"],
  ["image/jpeg", "jpg"],
  ["image/webp", "webp"],
]);

function isTextInput(target: EventTarget | null) {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable ||
      target.matches("input:not([type=file]), textarea, select"))
  );
}

export function listenForImagePaste(
  receive: (files: File[]) => void,
  blocked: () => void,
  canPaste = () => true,
) {
  let active = true;
  let reading = false;

  function paste(event: ClipboardEvent) {
    if (!canPaste() || isTextInput(event.target)) return;
    const files = Array.from(event.clipboardData?.files || []).filter((file) =>
      imageExtensions.has(file.type),
    );
    if (!files.length) return;
    event.preventDefault();
    receive(files);
  }

  async function controlPaste(event: KeyboardEvent) {
    if (
      !event.ctrlKey ||
      event.metaKey ||
      event.altKey ||
      event.shiftKey ||
      event.key.toLowerCase() !== "v" ||
      !canPaste() ||
      isTextInput(event.target)
    )
      return;

    // Keep the system paste path for ⌘V. Control-V reads only image data.
    event.preventDefault();
    if (reading || event.repeat) return;
    reading = true;
    try {
      const items = await navigator.clipboard.read();
      const files = [];
      for (const item of items) {
        const type = item.types.find((mime) => imageExtensions.has(mime));
        if (type) {
          const data = await item.getType(type);
          files.push(
            new File([data], "Clipboard image." + imageExtensions.get(type), {
              type,
            }),
          );
        }
      }
      if (active && canPaste() && files.length) receive(files);
    } catch {
      if (active && canPaste()) blocked();
    } finally {
      reading = false;
    }
  }

  window.addEventListener("paste", paste);
  window.addEventListener("keydown", controlPaste);
  return () => {
    active = false;
    window.removeEventListener("paste", paste);
    window.removeEventListener("keydown", controlPaste);
  };
}
