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
  ChevronLeft,
  ChevronRight,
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
  const rail = useRef<HTMLDivElement>(null);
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
  const pages = useMemo(
    () =>
      queue.map((id) => byId.get(id)).filter((photo) => photo !== undefined),
    [queue, byId],
  );
  const count = pages.length;
  const loop = count > 1;
  const start = loop ? 1 : 0;
  const [index, setIndex] = useState(start);
  const initialId = useRef(queue[0]);
  const visibleId = useRef(queue[0]);
  const target = useRef(start);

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
      setQueue([...retained, ...shuffled(added)]);
    }
  }, [byId, queue]);

  useLayoutEffect(() => {
    if (!count) return;
    const current = pages.findIndex(
      (image) => image.image_id === visibleId.current,
    );
    const position = Math.max(0, current);
    visibleId.current = pages[position].image_id;
    target.current = position + start;
    const node = rail.current!;
    node.scrollTo({
      left: target.current * node.clientWidth,
      behavior: "instant",
    });
    setIndex(target.current);
  }, [queue, count, start]);

  const turn = useCallback(
    (direction: number) => {
      if (!loop) return;
      const next = target.current + direction;
      if (next < 0 || next > count + 1) return;
      target.current = next;
      const node = rail.current!;
      node.scrollTo({
        left: next * node.clientWidth,
        behavior: reduceMotion() ? "instant" : "smooth",
      });
    },
    [count, loop],
  );

  useEffect(() => {
    const node = rail.current!;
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

    function settle() {
      if (!node.clientWidth) return;
      const position = Math.round(node.scrollLeft / node.clientWidth);
      // The matching image at the other end makes this jump visually identical.
      const wrapped =
        position === 0 && loop
          ? count
          : position === count + 1 && loop
            ? 1
            : position;
      target.current = wrapped;
      if (pages[wrapped - start]) {
        visibleId.current = pages[wrapped - start].image_id;
      }
      if (wrapped !== position) {
        node.scrollTo({
          left: wrapped * node.clientWidth,
          behavior: "instant",
        });
      }
      setIndex(wrapped);
    }

    node.addEventListener("wheel", wheel, { passive: false });
    node.addEventListener("scrollend", settle);
    const resize = new ResizeObserver(() => {
      if (!node.clientWidth) return;
      node.scrollTo({
        left: target.current * node.clientWidth,
        behavior: "instant",
      });
    });
    resize.observe(node);
    return () => {
      resize.disconnect();
      node.removeEventListener("wheel", wheel);
      node.removeEventListener("scrollend", settle);
    };
  }, [count, loop, turn, queue, start]);

  useEffect(() => {
    if (!autoPlay || !loop) return;
    const area = region.current!;
    const node = rail.current!;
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
    node.addEventListener("scrollend", schedule);
    document.addEventListener("visibilitychange", schedule);
    return () => {
      window.clearTimeout(timer);
      observer.disconnect();
      area.removeEventListener("pointerenter", hover);
      area.removeEventListener("pointerleave", hover);
      area.removeEventListener("focusin", focus);
      area.removeEventListener("focusout", focus);
      node.removeEventListener("scrollend", schedule);
      document.removeEventListener("visibilitychange", schedule);
    };
  }, [autoPlay, loop, turn, queue]);

  function edge(image: Photo) {
    return (
      <div className="album-leaf album-edge" aria-hidden="true" inert>
        <img src={photo(image)} alt="" loading="lazy" draggable={false} />
      </div>
    );
  }

  return (
    <div className="album-pages" ref={region}>
      <div
        className="page-rail"
        ref={rail}
        role="group"
        aria-label={name + " album pages"}
        tabIndex={loop ? 0 : undefined}
        onScroll={(event) => {
          const node = event.currentTarget;
          if (node.clientWidth)
            setIndex(Math.round(node.scrollLeft / node.clientWidth));
        }}
        onKeyDown={(event) => {
          if (!loop || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
          event.preventDefault();
          if (event.target !== rail.current)
            rail.current?.focus({ preventScroll: true });
          turn(event.key === "ArrowRight" ? 1 : -1);
        }}
      >
        {loop && edge(pages[count - 1])}
        {pages.map((image, number) => (
          <div
            className="album-leaf"
            key={image.image_id}
            inert={number + start !== index}
          >
            <ImagePage image={image} position={number + 1} open={open} />
          </div>
        ))}
        {loop && edge(pages[0])}
      </div>
      {loop && (
        <>
          <button
            type="button"
            className="page-turn previous"
            aria-label={"Previous page in " + name}
            onClick={() => turn(-1)}
          >
            <ChevronLeft />
          </button>
          <button
            type="button"
            className="page-turn next"
            aria-label={"Next page in " + name}
            onClick={() => turn(1)}
          >
            <ChevronRight />
          </button>
        </>
      )}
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
  const book = useRef<HTMLDivElement>(null);
  return (
    <article
      className={over ? "album drop-over" : "album"}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      <h2 className="album-heading">
        <button
          className="album-handle"
          title={name}
          onClick={() => expand(from(book.current!))}
        >
          <span>{name}</span>
          <ArrowUpRight aria-hidden="true" />
        </button>
      </h2>
      <div className="album-book" ref={book}>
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
      </div>
    </article>
  );
}
