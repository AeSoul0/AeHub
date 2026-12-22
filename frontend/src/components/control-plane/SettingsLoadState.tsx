/**
 * @file frontend/src/components/control-plane/SettingsLoadState.tsx
 * @description Initial loading and retry states for the settings, setup, tools and voice pages.
 */
import styles from "@/components/control-plane/control.module.css";
import { LoadError, Loading } from "@/components/ui/LoadState";

interface Props {
    error: string | null;
    refresh: () => Promise<void>;
    loading: string;
    unavailable?: string;
}

export default function SettingsLoadState({ error, refresh, loading, unavailable }: Props) {
    return (
        <main className={styles.page}>
            {error ? (
                <LoadError error={error} onRetry={() => void refresh()}>
                    {unavailable}
                </LoadError>
            ) : (
                <Loading>{loading}</Loading>
            )}
        </main>
    );
}
