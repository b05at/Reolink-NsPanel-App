package at.reolinkpanel.viewer;

import android.content.Context;
import android.os.PowerManager;

/** Welche Bildschirme der App gerade sichtbar sind. */
final class AppState {
    private AppState() {}

    /** Anzahl sichtbarer Activities dieser App. */
    static volatile int visible = 0;
    /** true, wenn das Livebild gerade sichtbar ist. */
    static volatile boolean liveVisible = false;
    /**
     * true, wenn zuletzt eine andere App vorne war (die App wurde bei eingeschaltetem
     * Display verlassen). Nach einem Klingel-Anruf kehrt das Panel dann dorthin zurück.
     */
    static volatile boolean otherAppInFront = false;

    static void started() {
        visible++;
        otherAppInFront = false;
    }

    /** Nach dem Herunterzählen in onStop aufrufen. */
    static void stopped(Context c, boolean changingConfig) {
        visible--;
        if (visible <= 0 && !changingConfig) {
            PowerManager pm = (PowerManager) c.getSystemService(Context.POWER_SERVICE);
            // Display noch an -> Nutzer ist zu einer anderen App/zum Launcher gewechselt
            otherAppInFront = pm != null && pm.isInteractive();
        }
    }
}
