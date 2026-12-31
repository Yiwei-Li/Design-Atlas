import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type ReactNode,
} from "react";
import {
  ArrowUpRight,
  ImagePlus,
  X,
} from "lucide-react";
import { photo, type Photo } from "./images";

export type Origin = { element: HTMLElement; rect: DOMRect };
export const internalDrag = "application/x-atlas";

export function from(element: HTMLElement): Origin {
  return { element, rect: element.getBoundingClientRect() };
}

export const reducedMotionQuery = "(prefers-reduced-motion: reduce)";
const reduceMotion = () => matchMedia(reducedMotionQuery).matches;

const minimumAlbumDwellSeconds = 3;
const maximumAlbumDwellSeconds = 10;

function albumDwell() {
  const now = Date.now();
  const seconds =
    minimumAlbumDwellSeconds +
    Math.floor(
      Math.random() * (maximumAlbumDwellSeconds - minimumAlbumDwellSeconds),
    );
  // Align to whole seconds so independently timed albums can occasionally turn together.
  return (Math.ceil(now / 1000) + seconds) * 1000 - now;
}

function shuffled(ids: string[]) {
  const order = [...ids];
  for (let end = order.length - 1; end > 0; end--) {
    const pick = Math.floor(Math.random() * (end + 1));
    [order[end], order[pick]] = [order[pick], order[end]];
  }
  return order;
}

function collapsed(panel: DOMRect, source?: DOMRect) {
  if (!source?.width || !source.height) return "translateY(16px) scale(.97)";
  const x = source.left + source.width / 2 - (panel.left + panel.width / 2);
  const y = source.top + source.height / 2 - (panel.top + panel.height / 2);
  return `translate(${x}px, ${y}px) scale(${source.width / panel.width}, ${source.height / panel.height})`;
}

export function Modal({
  title,
  hideTitle = false,
  close,
  canClose,
  children,
  origin,
  size = "",
  onDrop,
  onDragOver,
  onDragLeave,
  over = false,
}: {
  title: string;
  hideTitle?: boolean;
  close: () => void;
  canClose?: () => boolean;
  children: ReactNode;
  origin?: Origin;
  size?: "wide" | "collection" | "settings" | "";
  onDrop?: (event: DragEvent<HTMLDialogElement>) => void;
  onDragOver?: (event: DragEvent<HTMLDialogElement>) => void;
  onDragLeave?: (event: DragEvent<HTMLDialogElement>) => void;
  over?: boolean;
}) {
  const heading = useId();
  const ref = useRef<HTMLDialogElement>(null);
  const motion = useRef<Animation>(undefined);
  const closing = useRef(false);

  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    if (!reduceMotion()) {
      motion.current = dialog.animate(
        [
          {
            transform: collapsed(dialog.getBoundingClientRect(), origin?.rect),
            opacity: 0.35,
          },
          { transform: "none", opacity: 1 },
        ],
        { duration: 440, easing: "cubic-bezier(.2,.76,.25,1)" },
      );
    }
    return () => {
      motion.current?.cancel();
      dialog.close();
    };
  }, []);

  function dismiss() {
    if (closing.current || (canClose && !canClose())) return;
    const dialog = ref.current!;
    if (reduceMotion()) {
      close();
      return;
    }
    closing.current = true;
    dialog.dataset.closing = "";
    const transform = getComputedStyle(dialog).transform;
    const opacity = getComputedStyle(dialog).opacity;
    motion.current?.cancel();
    const live = origin?.element.getBoundingClientRect();
    const source = live?.width && live.height ? live : origin?.rect;
    motion.current = dialog.animate(
      [
        { transform, opacity },
        {
          transform: collapsed(dialog.getBoundingClientRect(), source),
          opacity: 0,
        },
      ],
      {
        duration: 260,
        easing: "cubic-bezier(.42,0,.65,.42)",
        fill: "forwards",
      },
    );
    motion.current.onfinish = close;
  }

  return (
    <dialog
      ref={ref}
      aria-label={hideTitle ? title : undefined}
      aria-labelledby={hideTitle ? undefined : heading}
      className={`atlas-dialog ${size}${over ? " drop-over" : ""}`}
      onCancel={(event) => {
        event.preventDefault();
        dismiss();
      }}
      onClick={(event) => {
        if (event.target === ref.current) {
          const box = event.currentTarget.getBoundingClientRect();
          if (
            event.clientX < box.left ||
            event.clientX > box.right ||
            event.clientY < box.top ||
            event.clientY > box.bottom
          )
            dismiss();
        }
      }}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      <section>
        <header
          className={hideTitle ? "dialog-heading close-only" : "dialog-heading"}
        >
          {!hideTitle && <h2 id={heading}>{title}</h2>}
          <button
            type="button"
            className="icon-button"
            aria-label="Close"
            onClick={dismiss}
          >
            <X />
          </button>
        </header>
        {children}
      </section>
    </dialog>
  );
}

export function ImagePage({
  image,
  position,
  open,
}: {
  image: Photo;
  position: number;
  open: (image: Photo, element: HTMLElement) => void;
}) {
  return (
    <button
      type="button"
      className="page-image"
      aria-label={"Open image " + position}
      draggable
      onDragStart={(event) => {
        event.dataTransfer.setData(internalDrag, image.image_id);
        event.dataTransfer.effectAllowed = "move";
      }}
      onClick={(event) => open(image, event.currentTarget)}
    >
      <img
        src={photo(image)}
        alt=""
        loading="lazy"
        decoding="async"
        draggable={false}
      />
    </button>
  );
}

const albumTiltLagMs = 220;

function attachAlbumTilt(frame: HTMLDivElement) {
  const motion = matchMedia(reducedMotionQuery);
  let animationFrame: number | undefined;
  let pointer: { x: number; y: number } | undefined;
  let targetX = 0;
  let targetY = 0;
  let x = 0;
  let y = 0;
  let lastFrame = 0;

  function stop() {
    if (animationFrame !== undefined) cancelAnimationFrame(animationFrame);
    animationFrame = undefined;
    pointer = undefined;
    targetX = targetY = x = y = lastFrame = 0;
    delete frame.dataset.tilting;
    frame.style.removeProperty("--album-tilt-x");
    frame.style.removeProperty("--album-tilt-y");
  }

  function animate(time: number) {
    animationFrame = undefined;
    if (pointer) {
      const { left, top, width, height } = frame.getBoundingClientRect();
      if (width && height) {
        targetX = Math.max(-1, Math.min(1, (2 * (pointer.x - left)) / width - 1));
        targetY = Math.max(-1, Math.min(1, (2 * (pointer.y - top)) / height - 1));
      }
      pointer = undefined;
    }

    const elapsed = lastFrame ? Math.min(time - lastFrame, 50) : 1000 / 60;
    const weight = 1 - Math.exp(-elapsed / albumTiltLagMs);
    x += (targetX - x) * weight;
    y += (targetY - y) * weight;
    const settled = Math.abs(targetX - x) < 0.005 && Math.abs(targetY - y) < 0.005;
    if (settled) {
      x = targetX;
      y = targetY;
    }
    frame.style.setProperty("--album-tilt-x", String(x));
    frame.style.setProperty("--album-tilt-y", String(y));
    lastFrame = settled ? 0 : time;
    if (!settled) schedule();
  }

  function schedule() {
    if (animationFrame === undefined) animationFrame = requestAnimationFrame(animate);
  }

  function move(event: PointerEvent) {
    if (motion.matches || event.pointerType !== "mouse" || event.buttons) return;
    pointer = { x: event.clientX, y: event.clientY };
    frame.dataset.tilting = "";
    schedule();
  }

  function reset() {
    if (!frame.hasAttribute("data-tilting")) return;
    pointer = undefined;
    targetX = targetY = 0;
    delete frame.dataset.tilting;
    schedule();
  }

  frame.addEventListener("pointermove", move);
  frame.addEventListener("pointerleave", reset);
  frame.addEventListener("pointercancel", reset);
  frame.addEventListener("dragstart", reset);
  motion.addEventListener("change", stop);
  return () => {
    stop();
    frame.removeEventListener("pointermove", move);
    frame.removeEventListener("pointerleave", reset);
    frame.removeEventListener("pointercancel", reset);
    frame.removeEventListener("dragstart", reset);
    motion.removeEventListener("change", stop);
  };
}

type AlbumPreview = {
  current: string;
  previous?: string;
  incoming?: string;
};

function alignAlbumPageMarks(region: HTMLDivElement) {
  const album = region.closest(".album")!;
  const canvas = region.closest(".library-canvas");
  const controls = region.querySelectorAll<HTMLButtonElement>(".album-page-control");

  function align() {
    const ratio = window.devicePixelRatio;
    const snap = (value: number) => Math.round(value * ratio) / ratio;
    for (const control of controls) {
      const box = control.getBoundingClientRect();
      const style = getComputedStyle(control);
      const mark = control.querySelector("canvas")!;
      const pixelWidth = Math.round(parseFloat(style.getPropertyValue("--album-mark-width")) * ratio);
      const pixelHeight = Math.round(parseFloat(style.getPropertyValue("--album-mark-height")) * ratio);
      const width = pixelWidth / ratio;
      const height = pixelHeight / ratio;
      const left = control.classList.contains("previous")
        ? box.left + parseFloat(style.paddingLeft)
        : box.right - parseFloat(style.paddingRight) - width;
      const top = box.top + (box.height - height) / 2;
      // Paint at bitmap size, then scale so each bitmap pixel maps to a device pixel.
      mark.style.width = pixelWidth + "px";
      mark.style.height = pixelHeight + "px";
      mark.style.left = snap(left) - box.left + "px";
      mark.style.top = snap(top) - box.top + "px";
      mark.style.transform = `scale(${1 / ratio})`;
      if (mark.width === pixelWidth && mark.height === pixelHeight) continue;
      mark.width = pixelWidth;
      mark.height = pixelHeight;
      const context = mark.getContext("2d")!;
      context.fillStyle = style.color;
      context.beginPath();
      context.roundRect(0, 0, pixelWidth, pixelHeight, pixelWidth / 2);
      context.fill();
    }
  }

  function alignVisible() {
    if (album.matches(":hover") || region.contains(document.activeElement)) align();
  }

  const observer = new ResizeObserver(alignVisible);
  observer.observe(region);
  album.addEventListener("pointerenter", align);
  region.addEventListener("focusin", align);
  canvas?.addEventListener("scroll", alignVisible, { passive: true });
  window.addEventListener("resize", alignVisible);
  alignVisible();
  return () => {
    observer.disconnect();
    album.removeEventListener("pointerenter", align);
    region.removeEventListener("focusin", align);
    canvas?.removeEventListener("scroll", alignVisible);
    window.removeEventListener("resize", alignVisible);
  };
}

function AlbumPages({
  categoryId,
  name,
  images,
  open,
  autoPlay,
}: {
  categoryId: number;
  name: string;
  images: Photo[];
  open: (image: Photo, element: HTMLElement) => void;
  autoPlay: boolean;
}) {
  const region = useRef<HTMLDivElement>(null);
  const frame = useRef<HTMLDivElement>(null);
  const storedStartKey = "atlas:album-start:" + categoryId;
  const [queue, setQueue] = useState(() => {
    const ids = images.map((image) => image.image_id);
    const order = shuffled(ids);
    try {
      const lastId = localStorage.getItem(storedStartKey);
      if (order.length > 1 && order[0] === lastId) {
        const pick = 1 + Math.floor(Math.random() * (order.length - 1));
        [order[0], order[pick]] = [order[pick], order[0]];
      }
    } catch {
      // The shuffled queue also works with browser storage disabled.
    }
    return order;
  });
  const byId = useMemo(
    () => new Map(images.map((image) => [image.image_id, image])),
    [images],
  );
  const loop = queue.length > 1;
  const [preview, setPreview] = useState<AlbumPreview>({ current: queue[0] });
  const image = byId.get(preview.current) ?? images[0];
  const initialId = useRef(queue[0]);

  useEffect(() => attachAlbumTilt(frame.current!), []);

  useLayoutEffect(() => {
    if (loop) return alignAlbumPageMarks(region.current!);
  }, [loop]);

  useEffect(() => {
    try {
      localStorage.setItem(storedStartKey, initialId.current);
    } catch {
      // Opening an album does not require storage permission.
    }
  }, [storedStartKey]);

  useLayoutEffect(() => {
    const retained = queue.filter((id) => byId.has(id));
    const seen = new Set(retained);
    const added = [...byId.keys()].filter((id) => !seen.has(id));
    if (retained.length !== queue.length || added.length) {
      const next = [...retained, ...shuffled(added)];
      setQueue(next);
      setPreview(({ current, previous, incoming }) => {
        if (!byId.has(current)) return { current: next[0] };
        return {
          current,
          previous: previous && byId.has(previous) ? previous : undefined,
          incoming: incoming && byId.has(incoming) ? incoming : undefined,
        };
      });
    }
  }, [byId, queue]);

  const turn = useCallback(
    (direction: number) => {
      if (!loop) return;
      setPreview((state) => {
        const target = queue.indexOf(state.incoming ?? state.current);
        const position = target < 0 ? queue.indexOf(state.current) : target;
        const id = queue[(position + direction + queue.length) % queue.length];
        if (id === state.previous)
          return { current: id, previous: state.current };
        return { ...state, incoming: id === state.current ? undefined : id };
      });
    },
    [loop, queue],
  );

  useEffect(() => {
    const node = frame.current!;
    let accumulated = 0;
    let lastEvent = 0;
    let lastTurn = -Infinity;
    let direction = 0;

    function wheel(event: WheelEvent) {
      if (event.ctrlKey || event.metaKey || !loop) return;
      const delta =
        Math.abs(event.deltaX) > Math.abs(event.deltaY)
          ? event.deltaX
          : event.deltaY;
      if (!delta) return;
      const now = performance.now();
      const nextDirection = Math.sign(delta);
      if (now - lastEvent > 160 || nextDirection !== direction) accumulated = 0;
      direction = nextDirection;
      lastEvent = now;
      event.preventDefault();
      if (now - lastTurn < 250) return;
      accumulated += Math.abs(delta) * (event.deltaMode ? 20 : 1);
      if (accumulated < 24) return;
      accumulated = 0;
      lastTurn = now;
      turn(direction);
    }

    node.addEventListener("wheel", wheel, { passive: false });
    return () => node.removeEventListener("wheel", wheel);
  }, [loop, turn]);

  useEffect(() => {
    if (!autoPlay || !loop) return;
    const area = region.current!;
    let onScreen = false;
    let hovered = area.matches(":hover");
    let focused = area.contains(document.activeElement);
    let timer: number | undefined;

    function schedule() {
      window.clearTimeout(timer);
      if (!onScreen || document.hidden || hovered || focused) return;
      timer = window.setTimeout(() => {
        turn(1);
        schedule();
      }, albumDwell());
    }

    function hover(event: PointerEvent) {
      hovered = event.type === "pointerenter";
      schedule();
    }

    function focus(event: FocusEvent) {
      focused =
        event.type === "focusin" ||
        (event.relatedTarget instanceof Node &&
          area.contains(event.relatedTarget));
      schedule();
    }

    const observer = new IntersectionObserver(
      ([entry]) => {
        onScreen = entry.intersectionRatio >= 0.35;
        schedule();
      },
      { threshold: 0.35 },
    );
    observer.observe(area);
    area.addEventListener("pointerenter", hover);
    area.addEventListener("pointerleave", hover);
    area.addEventListener("focusin", focus);
    area.addEventListener("focusout", focus);
    document.addEventListener("visibilitychange", schedule);
    return () => {
      window.clearTimeout(timer);
      observer.disconnect();
      area.removeEventListener("pointerenter", hover);
      area.removeEventListener("pointerleave", hover);
      area.removeEventListener("focusin", focus);
      area.removeEventListener("focusout", focus);
      document.removeEventListener("visibilitychange", schedule);
    };
  }, [autoPlay, loop, turn]);

  function showIncoming(id: string) {
    setPreview((state) =>
      state.incoming === id ? { current: id, previous: state.current } : state,
    );
  }

  const layers = [
    { id: preview.previous, stage: "previous" },
    { id: image.image_id, stage: "current" },
    { id: preview.incoming, stage: "incoming" },
  ];

  return (
    <div
      className="album-pages"
      ref={region}
      onKeyDown={(event) => {
        if (!loop || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
        event.preventDefault();
        turn(event.key === "ArrowRight" ? 1 : -1);
      }}
    >
      <div className="album-preview-row">
        <div
          className="album-preview"
          ref={frame}
          role="group"
          aria-label={name + " preview"}
          tabIndex={loop ? 0 : undefined}
          draggable
          onDragStart={(event) => {
            event.dataTransfer.setData(internalDrag, image.image_id);
            event.dataTransfer.effectAllowed = "move";
          }}
        >
          <div className="album-image-surface">
            {layers.map(({ id, stage }) => {
              const page = id && byId.get(id);
              if (!page || (stage !== "current" && id === image.image_id))
                return null;
              const incoming = stage === "incoming";
              return (
                <img
                  key={page.image_id}
                  className="album-photo"
                  data-stage={stage}
                  src={photo(page)}
                  alt=""
                  loading={incoming ? "eager" : "lazy"}
                  decoding="async"
                  draggable={false}
                  onLoad={incoming ? () => showIncoming(page.image_id) : undefined}
                  onError={incoming ? () => showIncoming(page.image_id) : undefined}
                />
              );
            })}
          </div>
        </div>
        {loop && (
          <>
            <button
              type="button"
              className="album-page-control previous"
              aria-label={"Previous photo in " + name}
              onClick={() => turn(-1)}
            >
              <canvas className="album-page-mark" aria-hidden="true" />
            </button>
            <button
              type="button"
              className="album-page-control next"
              aria-label={"Next photo in " + name}
              onClick={() => turn(1)}
            >
              <canvas className="album-page-mark" aria-hidden="true" />
            </button>
          </>
        )}
      </div>
      <div className="album-footer">
        {image.palette.length > 0 && (
          <div
            className="album-palette"
            role="img"
            aria-label={"Color palette: " + image.palette.join(", ")}
          >
            {image.palette.map((hex) => (
              <span key={hex} style={{ backgroundColor: hex }} />
            ))}
          </div>
        )}
        <button
          type="button"
          className="album-detail border"
          aria-label={"Detail for the current image in " + name}
          onClick={(event) => open(image, event.currentTarget)}
        >
          Detail
        </button>
      </div>
    </div>
  );
}

export function Album({
  categoryId,
  name,
  images,
  expand,
  open,
  add,
  autoPlay,
  over,
  onDragOver,
  onDragLeave,
  onDrop,
}: {
  categoryId: number;
  name: string;
  images: Photo[];
  expand: (origin: Origin) => void;
  open: (image: Photo, element: HTMLElement) => void;
  add: (element: HTMLElement) => void;
  autoPlay: boolean;
  over: boolean;
  onDragOver: (event: DragEvent<HTMLElement>) => void;
  onDragLeave: (event: DragEvent<HTMLElement>) => void;
  onDrop: (event: DragEvent<HTMLElement>) => void;
}) {
  const card = useRef<HTMLElement>(null);

  return (
    <article
      className={over ? "album drop-over" : "album"}
      ref={card}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      <h2 className="album-heading">
        <button
          className="album-handle"
          title={name}
          onClick={() => expand(from(card.current!))}
        >
          <span>{name}</span>
          <ArrowUpRight aria-hidden="true" />
        </button>
      </h2>
      {images.length ? (
        <AlbumPages
          categoryId={categoryId}
          name={name}
          images={images}
          open={open}
          autoPlay={autoPlay}
        />
      ) : (
        <button
          className="album-empty"
          onClick={(event) => add(event.currentTarget)}
        >
          <ImagePlus aria-hidden="true" />
          Add images
        </button>
      )}
    </article>
  );
}
