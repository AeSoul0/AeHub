/**
 * @file frontend/src/app/control-plane/guide/page.tsx
 * @description GUIDE: ÆHub's documentation inside the app (roadmap point 15,
 * ADR-115). The pages of docs/ by group, a search over their sections, the
 * page rendered from its Markdown with its contents beside it. The address
 * keeps the page (?page=user/guide.md) and the heading (#anchor), so a link
 * or the back button leads to the same place. The backend serves it only to
 * this computer (127.0.0.1): elsewhere the page says why, never a guess.
 */
"use client";

import { Suspense, lazy, useCallback, useEffect, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import GuideSidebar from "@/components/control-plane/guide/GuideSidebar";
import guide from "@/components/control-plane/guide/guide.module.css";
import { GUIDE_TEXT } from "@/components/control-plane/guide/guideText";
import { Empty, Loading, LoadError } from "@/components/ui/LoadState";
import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useText } from "@/lib/i18n";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

// The Markdown renderer loads with the first page shown: the GUIDE's first
// load stays inside the JavaScript budget (Z9).
const ManualMarkdown = lazy(() => import("@/components/control-plane/guide/ManualMarkdown"));

type ManualIndex = Schemas["ManualIndex"];
type ManualPage = Schemas["ManualPage"];

const FIRST_PAGE = "user/guide.md";

/** The page and heading the address names. */
function fromAddress(): { path: string; anchor: string } {
    if (typeof window === "undefined") {
        return { path: "", anchor: "" };
    }
    const path = new URLSearchParams(window.location.search).get("page") ?? "";
    return { path, anchor: decodeURIComponent(window.location.hash.replace(/^#/, "")) };
}

function scrollTo(anchor: string) {
    const target = anchor ? document.getElementById(anchor) : null;
    if (target) {
        target.scrollIntoView({ block: "start" });
    } else {
        window.scrollTo({ top: 0 });
    }
}

export default function GuidePage() {
    const t = useText(GUIDE_TEXT);
    const [index, setIndex] = useState<ManualIndex | null>(null);
    const [indexError, setIndexError] = useState<string | null>(null);
    const [wanted, setWanted] = useState<{ path: string; anchor: string } | null>(null);
    const [page, setPage] = useState<ManualPage | null>(null);
    const [pageError, setPageError] = useState<string | null>(null);

    const loadIndex = useCallback(async () => {
        try {
            const read = await getJson<ManualIndex>("/api/manual");
            setIndex(read);
            setIndexError(null);
            const asked = fromAddress();
            const first = read.pages.find((entry) => entry.path === FIRST_PAGE) ?? read.pages[0];
            setWanted(asked.path ? asked : first ? { path: first.path, anchor: "" } : null);
        } catch (failure) {
            setIndexError(errorMessage(failure));
        }
    }, []);

    useDeferredLoad(loadIndex);

    useEffect(() => {
        const back = () => setWanted(fromAddress());
        window.addEventListener("popstate", back);
        return () => window.removeEventListener("popstate", back);
    }, []);

    const path = wanted?.path ?? "";
    useEffect(() => {
        if (!path) {
            return;
        }
        let alive = true;
        getJson<ManualPage>(`/api/manual/page?path=${encodeURIComponent(path)}`)
            .then((read) => {
                if (alive) {
                    setPage(read);
                    setPageError(null);
                }
            })
            .catch((failure) => {
                if (alive) {
                    setPage(null);
                    setPageError(errorMessage(failure));
                }
            });
        return () => {
            alive = false;
        };
    }, [path]);

    // Once the page is on screen, its heading.
    const anchor = wanted?.anchor ?? "";
    const shownPath = page?.path;
    useEffect(() => {
        if (!shownPath) {
            return;
        }
        const frame = requestAnimationFrame(() => scrollTo(anchor));
        return () => cancelAnimationFrame(frame);
    }, [shownPath, anchor]);

    const open = useCallback((to: string, at: string) => {
        const address = `?page=${encodeURIComponent(to)}${at ? `#${encodeURIComponent(at)}` : ""}`;
        window.history.pushState(null, "", address);
        setWanted({ path: to, anchor: at });
        if (at) {
            requestAnimationFrame(() => scrollTo(at));
        }
    }, []);

    const contents =
        page?.headings.filter((heading) => heading.level === 2 || heading.level === 3) ?? [];

    return (
        <div className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
            </div>
            <p className={styles.muted}>{t.intro}</p>
            {indexError ? (
                <LoadError error={indexError} onRetry={() => void loadIndex()}>
                    {t.notLoaded}
                </LoadError>
            ) : !index ? (
                <Loading />
            ) : !index.available ? (
                <Empty>{t.notAvailable}</Empty>
            ) : (
                <div className={guide.layout}>
                    <GuideSidebar index={index} current={path} onOpen={open} />
                    <article className={guide.main} aria-label={page?.title ?? t.title}>
                        <p className={styles.sub}>{page?.path ?? path}</p>
                        {pageError ? (
                            <LoadError error={pageError}>{t.notOpened}</LoadError>
                        ) : !page || page.path !== path ? (
                            <Loading />
                        ) : (
                            <Suspense fallback={<Loading />}>
                                <ManualMarkdown path={page.path} text={page.text} onOpen={open} />
                            </Suspense>
                        )}
                    </article>
                    {contents.length > 0 && page?.path === path && (
                        <nav className={guide.contents} aria-label={t.contents}>
                            <p className={styles.h2}>{t.contents}</p>
                            <ul>
                                {contents.map((heading) => (
                                    <li key={heading.slug} data-level={heading.level}>
                                        <a
                                            href={`#${heading.slug}`}
                                            onClick={(event) => {
                                                event.preventDefault();
                                                open(path, heading.slug);
                                            }}
                                        >
                                            {heading.text.replace(/`/g, "")}
                                        </a>
                                    </li>
                                ))}
                            </ul>
                        </nav>
                    )}
                </div>
            )}
        </div>
    );
}
