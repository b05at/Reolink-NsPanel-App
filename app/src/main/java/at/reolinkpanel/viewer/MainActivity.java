package at.reolinkpanel.viewer;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.admin.DevicePolicyManager;
import android.content.ComponentName;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.media3.common.C;
import androidx.media3.common.MediaItem;
import androidx.media3.common.PlaybackException;
import androidx.media3.common.Player;
import androidx.media3.common.Tracks;
import androidx.media3.exoplayer.DefaultLoadControl;
import androidx.media3.exoplayer.ExoPlayer;
import androidx.media3.exoplayer.rtsp.RtspMediaSource;
import androidx.media3.exoplayer.source.MediaSource;
import androidx.media3.ui.AspectRatioFrameLayout;
import androidx.media3.ui.PlayerView;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Livebild einer Kamera bzw. Übersicht aller Kameras – Startbildschirm der App. */
public class MainActivity extends Activity implements MotionService.Listener {

    private static final long CONTROLS_TIMEOUT_MS = 8000;
    /** So lange darf es bis zum ersten Bild dauern, sonst gilt der Stream als nicht abspielbar. */
    private static final long FIRST_FRAME_TIMEOUT_MS = 15000;

    private PlayerView playerView;
    private ExoPlayer player;
    private DashboardView dashboard;
    private View controls, sidePanel, topLeft, ptzPanel, talkPanel;
    private TextView statusText, motionBadge, camChip;
    private ImageButton btnSound, btnZoom, btnSiren, btnPtz, btnLight, btnGrid, btnRec;
    private TextView btnStream;
    private DPadView dpad;

    // --- Kameras / Ansicht
    private List<Cam> cams = new ArrayList<>();
    private Cam cam;
    private boolean gridMode;
    private boolean started;
    /** Nach einem Ereignis automatisch zurück zur Übersicht. */
    private boolean returnToGrid;
    private String badgeCamId;

    // --- Stream-Auswahl mit automatischem Rückfall
    /** Eine Verbindungsvariante für das Livebild (Stream, Pfad, Transport). */
    private static class Variant {
        String stream, url, key;
        boolean tcp, vlc;
    }

    // --- VLC als Ersatz-Player
    private org.videolan.libvlc.LibVLC libVlc;
    private org.videolan.libvlc.MediaPlayer vlcPlayer;
    private org.videolan.libvlc.util.VLCVideoLayout vlcLayout;

    private final List<Variant> candidates = new ArrayList<>();
    /** Ab hier gehören die Varianten zum SD-Substream (davor: HD-Versuche). */
    private int firstSubIdx;
    private int candIdx;
    private boolean gotFrame;

    // --- Kamera-Befehle (Sirene, PTZ, Licht) – nacheinander im Hintergrund
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private ReolinkApi camApi;
    private boolean sirenOn = false;
    private boolean sirenBusy = false;
    private boolean lightOn = false;
    private boolean ptzMoving = false;
    private boolean ptzErrorShown = false;

    // --- Gegensprechen (Baichuan, Code aus ks-reolink-doorbell-intercom, Apache-2.0)
    private static final int REQ_MIC = 42;
    private static final long TALK_IDLE_CLOSE_MS = 30000;
    /** Kamera-ID -> unterstützt Sprechen (fehlt = noch unbekannt). */
    private static final java.util.Map<String, Boolean> TALK_SUPPORT = new java.util.HashMap<>();
    private final ExecutorService talkExecutor = Executors.newSingleThreadExecutor();
    private io.github.patrick11994.reolinkdoorbell.baichuan.BaichuanTalk talk;
    private io.github.patrick11994.reolinkdoorbell.MicCapture mic;
    private boolean talking;
    private ImageButton btnTalk;
    private TextView tvTalk;
    private final Runnable talkIdleClose = new Runnable() {
        @Override public void run() { closeTalk(); }
    };

    // --- Ton beim Klingeln automatisch für 1 Minute an
    private static final long RING_AUDIO_MS = 60000;
    private long ringAudioUntil;
    private final Runnable ringAudioEnd = new Runnable() {
        @Override public void run() {
            ringAudioUntil = 0;
            applyVolume();
            updateButtons();
        }
    };

    // --- Klingel-Oberfläche, Schloss und Webhook-Knöpfe
    private LinearLayout webhookPanel;
    private ImageButton btnLock;
    private boolean ringPending;
    private String ringPendingCam;

    // --- Anruf-Bildschirm beim Klingeln (nach ks-reolink-doorbell-intercom)
    private static final int CALL_NONE = 0, CALL_RINGING = 1, CALL_ACTIVE = 2;
    private static final long RING_CLOSE_MS = 60000;          // unbeantwortet: nach 1 Minute schließen
    private static final long CALL_END_MS = 10 * 60000;       // Gespräch: spätestens nach 10 Minuten beenden
    private static final long HIDE_AFTER_ANSWER_MS = 1000;    // Bedienung blendet sich im Gespräch aus
    private int callState = CALL_NONE;
    /** Klingel kam über einer anderen App: nach Auflegen dorthin zurück. */
    private boolean backToOtherApp;
    private String ringCamId;
    private boolean callSpeaker = true;
    private View callScreen, callControls;
    private LinearLayout callCards;
    private TextView tvCallName, tvMicChip, tvAnswer, tvSpeaker, tvHangup;
    private ImageButton btnAnswer, btnSpeaker, btnHangup, cardLock, cardLight;
    private CountdownRing hangupRing;
    private io.github.patrick11994.reolinkdoorbell.CallMode callMode;
    private final Runnable ringTimeout = new Runnable() {
        @Override public void run() { endCall(); }
    };
    private final Runnable callTimeout = new Runnable() {
        @Override public void run() { endCall(); }
    };
    /** Form des Bildschirms für den Anruf: 0 = quadratisch, 1 = Querformat, 2 = Hochformat. */
    private int callShape = 0;
    private boolean callLayoutDirty = true;
    private final Runnable hideCallControls = new Runnable() {
        @Override public void run() {
            if (callState == CALL_ACTIVE && !talking) callControls.setVisibility(View.GONE);
        }
    };
    private final ExecutorService hookExecutor = Executors.newSingleThreadExecutor();

    // --- Bildschirm-Timeout
    private boolean screenReleased;    // Display darf ausgeschaltet werden

    // --- Ersatz-Standbilder, falls RTSP nicht lädt
    private android.widget.ImageView snapView;
    private volatile boolean snapRunning;
    private Thread snapThread;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable sleepRunnable = new Runnable() {
        @Override public void run() { goToSleep(); }
    };
    private final Runnable sirenAutoOff = new Runnable() {
        @Override public void run() { setSiren(false); }
    };
    private final Runnable hideControls = new Runnable() {
        @Override public void run() { setControls(false); }
    };
    private final Runnable retry = new Runnable() {
        @Override public void run() { playCandidate(); }
    };
    private final Runnable firstFrameTimeout = new Runnable() {
        @Override public void run() { streamFailed("Kein Bild"); }
    };
    private final Runnable stallCheck = new Runnable() {
        @Override public void run() { scheduleRetry("Bild hängt – verbinde neu…"); }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        // Über dem Sperrbildschirm anzeigen und Display einschalten (Android 8.0 kompatibel).
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED
                | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON
                | WindowManager.LayoutParams.FLAG_DISMISS_KEYGUARD);
        Ui.fullscreen(this);
        setContentView(R.layout.activity_main);

        playerView = findViewById(R.id.player);
        dashboard = findViewById(R.id.dashboard);
        controls = findViewById(R.id.controls);
        sidePanel = findViewById(R.id.sidePanel);
        topLeft = findViewById(R.id.topLeft);
        ptzPanel = findViewById(R.id.ptzPanel);
        talkPanel = findViewById(R.id.talkPanel);
        webhookPanel = findViewById(R.id.webhookPanel);
        btnLock = findViewById(R.id.btnLock);
        callScreen = findViewById(R.id.callScreen);
        callControls = findViewById(R.id.callControls);
        callCards = findViewById(R.id.callCards);
        tvCallName = findViewById(R.id.tvCallName);
        tvMicChip = findViewById(R.id.tvMicChip);
        tvAnswer = findViewById(R.id.tvAnswer);
        tvSpeaker = findViewById(R.id.tvSpeaker);
        tvHangup = findViewById(R.id.tvHangup);
        btnAnswer = findViewById(R.id.btnAnswer);
        btnSpeaker = findViewById(R.id.btnSpeaker);
        btnHangup = findViewById(R.id.btnHangup);
        hangupRing = findViewById(R.id.hangupRing);
        callMode = new io.github.patrick11994.reolinkdoorbell.CallMode(this);
        // Anruf-Bildschirm passt sich an Format und Drehung an
        callScreen.addOnLayoutChangeListener(new View.OnLayoutChangeListener() {
            @Override public void onLayoutChange(View v, int l, int t, int r, int b, int ol, int ot, int or, int ob) {
                if (r - l != ol - or || b - t != ob - ot || callLayoutDirty) layoutCall();
            }
        });
        btnTalk = findViewById(R.id.btnTalk);
        tvTalk = findViewById(R.id.tvTalk);
        snapView = findViewById(R.id.snapView);
        vlcLayout = findViewById(R.id.vlcLayout);
        statusText = findViewById(R.id.status);
        motionBadge = findViewById(R.id.motionBadge);
        camChip = findViewById(R.id.camChip);
        btnRec = findViewById(R.id.btnRec);
        btnSound = findViewById(R.id.btnSound);
        btnStream = findViewById(R.id.btnStream);
        btnZoom = findViewById(R.id.btnZoom);
        btnSiren = findViewById(R.id.btnSiren);
        btnPtz = findViewById(R.id.btnPtz);
        btnLight = findViewById(R.id.btnLight);
        btnGrid = findViewById(R.id.btnGrid);
        dpad = findViewById(R.id.dpad);

        findViewById(R.id.touch).setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { toggleControls(); }
        });
        btnRec.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                startActivity(new Intent(MainActivity.this, RecordingsActivity.class));
            }
        });
        findViewById(R.id.btnSettings).setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                startActivity(new Intent(MainActivity.this, SettingsActivity.class));
            }
        });
        btnSound.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                toggleSound();
                showControls();
            }
        });
        btnLock.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { openLock(); }
        });
        btnSpeaker.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                callSpeaker = !callSpeaker;
                applyVolume();
                updateCallUi();
            }
        });
        btnHangup.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { endCall(); }
        });
        // Annehmen (beim Klingeln) bzw. Mikrofon (im Gespräch)
        btnAnswer.setOnTouchListener(new View.OnTouchListener() {
            @SuppressLint("ClickableViewAccessibility")
            @Override public boolean onTouch(View v, MotionEvent e) {
                boolean hold = !"toggle".equals(Prefs.talkMode(MainActivity.this));
                int a = e.getActionMasked();
                if (a == MotionEvent.ACTION_DOWN) v.setPressed(true);
                if (a == MotionEvent.ACTION_UP || a == MotionEvent.ACTION_CANCEL) v.setPressed(false);
                if (callState == CALL_RINGING) {
                    if (a == MotionEvent.ACTION_UP) answerCall();
                    return true;
                }
                if (hold) {
                    if (a == MotionEvent.ACTION_DOWN) talkDown();
                    else if (a == MotionEvent.ACTION_UP || a == MotionEvent.ACTION_CANCEL) talkUp();
                } else if (a == MotionEvent.ACTION_UP) {
                    if (talking) talkUp(); else talkDown();
                }
                return true;
            }
        });
        btnStream.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                String next = "sub".equals(Prefs.liveStream(MainActivity.this)) ? "main" : "sub";
                Prefs.sp(MainActivity.this).edit().putString("liveStream", next).apply();
                updateButtons();
                startLive();
                showControls();
            }
        });
        btnZoom.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                Prefs.sp(MainActivity.this).edit().putBoolean("zoom", !Prefs.zoom(MainActivity.this)).apply();
                applyZoom();
                updateButtons();
                if (gridMode) applyMode(); else showControls();
            }
        });
        btnSiren.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                if (sirenOn) setSiren(false);   // Ausschalten sofort, ohne Rückfrage
                else confirmSiren();
            }
        });
        btnLight.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { setLight(!lightOn); showControls(); }
        });
        btnPtz.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { setPtzVisible(ptzPanel.getVisibility() != View.VISIBLE); }
        });
        btnGrid.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                if (gridMode) switchToCam(cam != null ? cam.id : null, true);
                else showGrid();
            }
        });
        camChip.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { pickCamera(); }
        });
        motionBadge.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                if (badgeCamId != null && (gridMode || cam == null || !badgeCamId.equals(cam.id))) {
                    switchToCam(badgeCamId, false);
                }
            }
        });
        findViewById(R.id.btnPtzClose).setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { setPtzVisible(false); }
        });
        dpad.setListener(new DPadView.Listener() {
            @Override public void onDirection(String op) { ptz(op); }
        });
        View.OnTouchListener talkTouch = new View.OnTouchListener() {
            @SuppressLint("ClickableViewAccessibility")
            @Override public boolean onTouch(View v, MotionEvent e) {
                boolean hold = !"toggle".equals(Prefs.talkMode(MainActivity.this));
                switch (e.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        v.setPressed(true);
                        if (hold) talkDown();
                        else if (talking) talkUp(); else talkDown();
                        return true;
                    case MotionEvent.ACTION_UP:
                    case MotionEvent.ACTION_CANCEL:
                        v.setPressed(false);
                        if (hold) talkUp();
                        return true;
                    default:
                        return true;
                }
            }
        };
        btnTalk.setOnTouchListener(talkTouch);
        holdButton(findViewById(R.id.btnZoomIn), "ZoomInc");
        holdButton(findViewById(R.id.btnZoomOut), "ZoomDec");
        dashboard.setOnTileClick(new DashboardView.OnTileClick() {
            @Override public void onTile(Cam c) { switchToCam(c.id, true); }
        });

        updateButtons();
        updateSiren();
        updateLight();

        if (!Prefs.isConfigured(this)) {
            startActivity(new Intent(this, CameraEditActivity.class));
        } else {
            MotionService.start(this);
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (started && handleEventIntent(intent)) {
            screenReleased = false;
            applyMode();
            consumeRingPending();
            resetSleepTimer();
        }
    }

    @Override
    protected void onStart() {
        super.onStart();
        AppState.started();
        AppState.liveVisible = true;
        started = true;
        cams = Prefs.cameras(this);
        cam = Prefs.current(this);
        camApi = null;   // Einstellungen könnten sich geändert haben
        gridMode = cams.size() >= 2 && "grid".equals(Prefs.viewMode(this));
        boolean event = handleEventIntent(getIntent());
        UpdateNotifier.maybeCheck(this);
        // Zahnrad blau markieren, wenn ein Update bereitsteht
        findViewById(R.id.btnSettings).setActivated(UpdateNotifier.availableVersion(this) != null);
        // Klingel-Ton läuft noch: Abschalt-Zeitpunkt neu planen (onStop hat ihn entfernt)
        long left = ringAudioUntil - System.currentTimeMillis();
        if (left > 0) {
            handler.removeCallbacks(ringAudioEnd);
            handler.postDelayed(ringAudioEnd, left);
        } else {
            ringAudioUntil = 0;
        }
        updateButtons();
        MotionService.setListener(this);
        applyMode();
        applyMotion(MotionService.motionActive, MotionService.activeCamId, MotionService.activeRing);
        if (event) setControls(false); else showControls();
        consumeRingPending();
        resetSleepTimer();
    }

    @Override
    protected void onStop() {
        started = false;
        AppState.stopped(this, isChangingConfigurations());
        AppState.liveVisible = false;
        MotionService.clearListener(this);
        if (sirenOn) setSiren(false);   // Sirene nie unbeaufsichtigt weiterlaufen lassen
        closeTalk();                    // Mikrofon nie unbeaufsichtigt offen lassen
        resetCallState();               // Anruf-Bildschirm beim nächsten Start nicht wieder zeigen
        setPtzVisible(false);           // stoppt auch laufende Schwenks
        handler.removeCallbacksAndMessages(null);
        stopLive();   // spart CPU und WLAN, wenn das Display aus ist
        dashboard.stop();
        stopSnapFallback();
        screenReleased = false;
        if (returnToGrid) {
            returnToGrid = false;
            Prefs.setViewMode(this, "grid");
        }
        super.onStop();
    }

    @Override
    protected void onDestroy() {
        executor.shutdown();   // laufende Befehle (z. B. Stopp) noch abschließen
        if (libVlc != null) { libVlc.release(); libVlc = null; }
        talkExecutor.shutdown();
        hookExecutor.shutdown();
        super.onDestroy();
    }

    @Override
    public void onConfigurationChanged(android.content.res.Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        callLayoutDirty = true;   // Anruf-Bildschirm neu anordnen
        if (callState != CALL_NONE) callScreen.requestLayout();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) Ui.hideBars(this);
    }

    @Override
    public void onBackPressed() {
        // Am Panel nicht versehentlich beenden.
        if (ptzPanel.getVisibility() == View.VISIBLE) setPtzVisible(false);
        else if (!gridMode && cams.size() >= 2) showGrid();
        else showControls();
    }

    // ------------------------------------------------------------ Ansicht

    /** Ereignis-Intent (Bewegung/Klingel) auswerten. true = Ansicht wurde umgestellt. */
    private boolean handleEventIntent(Intent i) {
        if (i == null || !i.getBooleanExtra(MotionService.EXTRA_MOTION, false)) return false;
        String id = i.getStringExtra(MotionService.EXTRA_CAM);
        i.removeExtra(MotionService.EXTRA_MOTION);
        Cam c = Prefs.camera(this, id);
        if (c == null) return false;
        if (gridMode) returnToGrid = true;
        gridMode = false;
        selectCam(c);
        if (i.getBooleanExtra(MotionService.EXTRA_RING, false)) {
            i.removeExtra(MotionService.EXTRA_RING);
            backToOtherApp = i.getBooleanExtra(MotionService.EXTRA_FROM_OTHER_APP, false);
            i.removeExtra(MotionService.EXTRA_FROM_OTHER_APP);
            MotionService.cancelRingNotification(this);
            startRingAudio();
            ringPending = true;          // Klingel-Oberfläche nach dem Aufbau zeigen
            ringPendingCam = c.id;
        }
        return true;
    }

    private void selectCam(Cam c) {
        if (cam != null && !cam.id.equals(c.id)) {
            closeTalk();
            if (sirenOn) setSiren(false);
            setPtzVisible(false);
        }
        cam = c;
        camApi = null;
        lightOn = false;
        Prefs.setCurrent(this, c.id);
    }

    private void switchToCam(String id, boolean userChoice) {
        Cam c = Prefs.camera(this, id);
        if (c == null) return;
        if (userChoice) {
            returnToGrid = false;
            Prefs.setViewMode(this, "single");
        } else if (gridMode) {
            returnToGrid = true;
        }
        gridMode = false;
        selectCam(c);
        applyMode();
        showControls();
    }

    private void showGrid() {
        if (cams.size() < 2) return;
        closeTalk();
        if (sirenOn) setSiren(false);
        setPtzVisible(false);
        returnToGrid = false;
        gridMode = true;
        Prefs.setViewMode(this, "grid");
        applyMode();
        showControls();
    }

    private void applyMode() {
        cams = Prefs.cameras(this);
        if (cams.size() < 2) gridMode = false;
        if (cam == null) cam = Prefs.current(this);
        btnGrid.setVisibility(cams.size() >= 2 ? View.VISIBLE : View.GONE);
        btnGrid.setActivated(gridMode);
        boolean single = !gridMode;
        boolean hasCam = cam != null;
        boolean bell = hasCam && cam.doorbell;
        btnRec.setVisibility(single ? View.VISIBLE : View.GONE);
        btnSound.setVisibility(single ? View.VISIBLE : View.GONE);
        btnStream.setVisibility(single ? View.VISIBLE : View.GONE);
        btnPtz.setVisibility(single && hasCam && !bell ? View.VISIBLE : View.GONE);
        // Scheinwerfer/Sirene: sofort zeigen (außer Klingel), dann anhand der Kamera bestätigen
        btnLight.setVisibility(single && hasCam && !bell ? View.VISIBLE : View.GONE);
        btnSiren.setVisibility(single && hasCam && !bell ? View.VISIBLE : View.GONE);
        btnRec.setVisibility(single && hasCam ? View.VISIBLE : View.GONE);
        camChip.setText(gridMode ? "Alle Kameras ▾" : (cam != null ? cam.displayName() : "Kamera") + (cams.size() >= 2 ? " ▾" : ""));

        stopSnapFallback();
        if (gridMode) {
            stopLive();
            hideStatus();
            playerView.setVisibility(View.GONE);
            vlcLayout.setVisibility(View.GONE);
            dashboard.setVisibility(View.VISIBLE);
            dashboard.start(cams, Prefs.gridLive(this), Prefs.gridSeconds(this), Prefs.zoom(this));
            dashboard.setActive(MotionService.activeCamId, MotionService.motionActive, MotionService.activeRing);
        } else {
            dashboard.stop();
            dashboard.setVisibility(View.GONE);
            playerView.setVisibility(View.VISIBLE);
            startLive();
            if (hasCam) {
                probeCapabilities();
                probeTalk();
            }
        }
        updateLight();
        btnLock.setVisibility(single && hasCam && cam.hasLock() ? View.VISIBLE : View.GONE);
        buildWebhookButtons();
        setControls(controls.getVisibility() == View.VISIBLE);
    }

    private void pickCamera() {
        if (cams.size() < 2) { showControls(); return; }
        handler.removeCallbacks(hideControls);
        final List<String> labels = new ArrayList<>();
        labels.add("▦  Alle Kameras (Übersicht)");
        for (Cam c : cams) labels.add((c.doorbell ? "🔔  " : "◉  ") + c.displayName());
        new AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                .setTitle("Kamera wählen")
                .setItems(labels.toArray(new String[0]), new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int which) {
                        if (which == 0) showGrid();
                        else switchToCam(cams.get(which - 1).id, true);
                    }
                })
                .setOnDismissListener(new DialogInterface.OnDismissListener() {
                    @Override public void onDismiss(DialogInterface dialog) {
                        Ui.hideBars(MainActivity.this);
                        showControls();
                    }
                })
                .show();
    }

    // ------------------------------------------------------------ Bewegung / Klingel

    @Override
    public void onMotionChanged(final boolean active, final String camId, final boolean ring) {
        runOnUiThread(new Runnable() {
            @Override public void run() {
                if (!started) return;
                // Klingeln: sofort auf die Türklingel umschalten
                if (active && ring && camId != null && (gridMode || cam == null || !camId.equals(cam.id))) {
                    switchToCam(camId, false);
                }
                if (active && ring) {
                    startRingAudio();
                    enterRingMode(camId);
                }
                if (active) screenReleased = false;
                applyMotion(active, camId, ring);
                // Ereignis vorbei -> zurück zur Übersicht, falls von dort gekommen (nicht während eines Anrufs)
                if (!active && returnToGrid && callState == CALL_NONE) showGrid();
                resetSleepTimer();
            }
        });
    }

    private void applyMotion(boolean active, String camId, boolean ring) {
        badgeCamId = active ? camId : null;
        if (active) {
            Cam c = Prefs.camera(this, camId);
            String name = c != null && cams.size() >= 2 ? " – " + c.displayName() : "";
            motionBadge.setText((ring ? "🔔 ES HAT GELÄUTET" : "● BEWEGUNG") + name);
            motionBadge.setVisibility(callState != CALL_NONE ? View.GONE : View.VISIBLE);
        } else {
            motionBadge.setVisibility(View.GONE);
        }
        if (gridMode) dashboard.setActive(camId, active, ring);
        updateKeepOn();
    }

    private void updateKeepOn() {
        boolean managed = effectiveTimeoutMs() != -1 && !screenReleased;
        if (managed || MotionService.motionActive || sirenOn || callState != CALL_NONE) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        } else {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        }
    }

    // ------------------------------------------------------------ Livebild

    /**
     * Baut die Liste der Verbindungsvarianten. Reolink-Firmwares unterscheiden sich beim
     * RTSP-Pfad (Preview_01_sub / h264Preview_01_sub / h265Preview_01_sub) und manche
     * liefern nur per UDP bzw. nur per TCP zuverlässig. Die zuletzt funktionierende
     * Variante wird pro Kamera gespeichert und zuerst probiert.
     * SD = Substream. HD versucht zuerst ext, dann main; klappt das nicht, geht es auf SD zurück.
     */
    private void startLive() {
        candidates.clear();
        if (cam == null) {
            candIdx = 0;
            playCandidate();
            return;
        }
        ReolinkApi a = ReolinkApi.from(cam);
        String custom = cam.rtspPath.trim();
        if (!custom.isEmpty()) {
            // Eigene URL bzw. eigener Pfad aus den Kamera-Einstellungen
            addVariant("sub", a.rtspUrlCustom(custom), true, false);
            addVariant("sub", a.rtspUrlCustom(custom), false, false);
            addVariant("sub", a.rtspUrlCustom(custom), true, true);
            addVariant("sub", a.rtspUrlCustom(custom), false, true);
            firstSubIdx = 0;
        } else {
            boolean hd = !"sub".equals(Prefs.liveStream(this));
            if (hd) {
                for (String st : new String[]{"ext", "main"}) addPathVariants(a, st);
            }
            firstSubIdx = candidates.size();
            addPathVariants(a, "sub");
            // VLC-Engine als Ersatz (verträgt mehr Reolink-Firmwares)
            addVariant("sub", a.rtspUrlCustom("Preview_01_sub"), true, true);
            addVariant("sub", a.rtspUrlCustom("h264Preview_01_sub"), true, true);
            addVariant("sub", a.rtspUrlCustom("Preview_01_sub"), false, true);
            // bewährte Variante nach vorne holen (nur innerhalb der SD-Varianten bzw. als erste HD-Variante)
            String good = Prefs.sp(this).getString("rtspOk_" + cam.id, null);
            if (good != null) {
                for (int i = 0; i < candidates.size(); i++) {
                    Variant v = candidates.get(i);
                    if (good.equals(v.key) && "sub".equals(v.stream) && i >= firstSubIdx) {
                        candidates.remove(i);
                        candidates.add(firstSubIdx, v);
                        break;
                    }
                }
            }
        }
        candIdx = 0;
        playCandidate();
    }

    private void addPathVariants(ReolinkApi a, String stream) {
        for (String prefix : new String[]{"", "h264", "h265"}) {
            String url = a.rtspUrlCustom(prefix + "Preview_01_" + stream);
            addVariant(stream, url, true, false);
            addVariant(stream, url, false, false);
        }
    }

    private void addVariant(String stream, String url, boolean tcp, boolean vlc) {
        Variant v = new Variant();
        v.stream = stream;
        v.url = url;
        v.tcp = tcp;
        v.vlc = vlc;
        // Schlüssel ohne Zugangsdaten
        v.key = (vlc ? "vlc:" : "") + url.substring(url.indexOf('@') + 1) + (tcp ? "|tcp" : "|udp");
        candidates.add(v);
    }

    private boolean isHdAttempt() {
        return candIdx < firstSubIdx;
    }

    private void playCandidate() {
        stopLive();
        if (gridMode) return;
        if (cam == null || candidates.isEmpty()) {
            showStatus("Noch keine Kamera eingerichtet –\nüber ⚙ → Kamera hinzufügen");
            return;
        }
        final Variant v = candidates.get(candIdx);
        gotFrame = false;
        if (!snapRunning) {
            showStatus((isHdAttempt() ? "Verbinde (HD)…" : "Verbinde…")
                    + (candIdx > 0 ? "  Variante " + (candIdx + 1) + "/" + candidates.size() : ""));
        }

        playerView.setVisibility(v.vlc ? View.GONE : View.VISIBLE);
        vlcLayout.setVisibility(v.vlc ? View.VISIBLE : View.GONE);
        if (v.vlc) {
            playVlc(v);
            return;
        }

        DefaultLoadControl loadControl = new DefaultLoadControl.Builder()
                .setBufferDurationsMs(1000, 3000, 250, 500)   // geringe Verzögerung
                .build();
        player = new ExoPlayer.Builder(this).setLoadControl(loadControl).build();
        player.setVolume(audioOn() && !talking ? 1f : 0f);
        playerView.setPlayer(player);
        applyZoom();

        MediaSource source = new RtspMediaSource.Factory()
                .setForceUseRtpTcp(v.tcp)          // false = UDP, bei Bedarf automatisch TCP
                .setTimeoutMs(8000)
                .createMediaSource(MediaItem.fromUri(Uri.parse(v.url)));

        player.addListener(new Player.Listener() {
            @Override
            public void onRenderedFirstFrame() { onFirstFrame(v); }

            @Override
            public void onTracksChanged(Tracks tracks) {
                // Video vorhanden, aber vom Panel nicht dekodierbar (z. B. 4K H.265)
                if (tracks.containsType(C.TRACK_TYPE_VIDEO) && !tracks.isTypeSupported(C.TRACK_TYPE_VIDEO, false)) {
                    streamFailed("Videoformat nicht unterstützt");
                }
            }

            @Override
            public void onPlaybackStateChanged(int state) {
                if (state == Player.STATE_READY) {
                    handler.removeCallbacks(stallCheck);
                } else if (state == Player.STATE_BUFFERING && gotFrame) {
                    handler.removeCallbacks(stallCheck);
                    handler.postDelayed(stallCheck, 12000);
                } else if (state == Player.STATE_ENDED) {
                    scheduleRetry("Stream beendet – verbinde neu…");
                }
            }

            @Override
            public void onPlayerError(PlaybackException error) {
                streamFailed(error.getErrorCodeName().replace("ERROR_CODE_", ""));
            }
        });
        player.setMediaSource(source);
        player.prepare();
        player.setPlayWhenReady(true);
        handler.postDelayed(firstFrameTimeout, FIRST_FRAME_TIMEOUT_MS);
    }

    /** Erstes Bild ist da – Variante merken, Ersatzbilder und Meldung weg. */
    private void onFirstFrame(Variant v) {
        gotFrame = true;
        stopSnapFallback();
        handler.removeCallbacks(firstFrameTimeout);
        handler.removeCallbacks(stallCheck);
        handler.removeCallbacks(retry);
        hideStatus();
        if (cam != null) Prefs.sp(this).edit().putString("rtspOk_" + cam.id, v.key).apply();
    }

    /** Wiedergabe über VLC (libVLC) – hardwarebeschleunigt, wenig CPU. */
    private void playVlc(final Variant v) {
        try {
            if (libVlc == null) {
                java.util.ArrayList<String> opts = new java.util.ArrayList<>();
                opts.add("--network-caching=400");
                opts.add("--no-stats");
                opts.add("--no-sub-autodetect-file");
                libVlc = new org.videolan.libvlc.LibVLC(this, opts);
            }
            vlcPlayer = new org.videolan.libvlc.MediaPlayer(libVlc);
            vlcPlayer.attachViews(vlcLayout, null, false, false);
            applyZoom();
            org.videolan.libvlc.Media m = new org.videolan.libvlc.Media(libVlc, Uri.parse(v.url));
            m.setHWDecoderEnabled(true, false);
            m.addOption(":network-caching=400");
            if (v.tcp) m.addOption(":rtsp-tcp");
            vlcPlayer.setMedia(m);
            m.release();
            vlcPlayer.setVolume(audioOn() && !talking ? 100 : 0);
            final org.videolan.libvlc.MediaPlayer mp = vlcPlayer;
            vlcPlayer.setEventListener(new org.videolan.libvlc.MediaPlayer.EventListener() {
                @Override
                public void onEvent(org.videolan.libvlc.MediaPlayer.Event ev) {
                    if (mp != vlcPlayer) return;   // veralteter Player
                    switch (ev.type) {
                        case org.videolan.libvlc.MediaPlayer.Event.Vout:
                            if (ev.getVoutCount() > 0) {
                                applyZoom();   // Skalierung nach dem Start der Videoausgabe erneut setzen
                                if (!gotFrame) onFirstFrame(v);
                            }
                            break;
                        case org.videolan.libvlc.MediaPlayer.Event.EncounteredError:
                            streamFailed("VLC_FEHLER");
                            break;
                        case org.videolan.libvlc.MediaPlayer.Event.EndReached:
                        case org.videolan.libvlc.MediaPlayer.Event.Stopped:
                            if (gotFrame) scheduleRetry("Verbindung unterbrochen – verbinde neu…");
                            else streamFailed("VLC_ENDE");
                            break;
                        default:
                            break;
                    }
                }
            });
            vlcPlayer.play();
            handler.postDelayed(firstFrameTimeout, FIRST_FRAME_TIMEOUT_MS);
        } catch (Throwable t) {
            // VLC nicht verfügbar (z. B. Architektur) – nächste Variante
            streamFailed("VLC: " + t.getClass().getSimpleName());
        }
    }

    /** Stream ließ sich nicht abspielen: nächste Variante probieren oder neu verbinden. */
    private void streamFailed(String reason) {
        if (player == null && vlcPlayer == null) return;
        handler.removeCallbacks(firstFrameTimeout);
        if (gotFrame) {
            // lief schon – gleiche Variante erneut verbinden
            scheduleRetry("Verbindung unterbrochen – verbinde neu…");
            return;
        }
        if (candIdx < candidates.size() - 1) {
            boolean wasHd = isHdAttempt();
            candIdx++;
            if (wasHd && !isHdAttempt()) {
                // Alle HD-Varianten gescheitert -> dauerhaft auf SD zurück
                Prefs.sp(this).edit().putString("liveStream", "sub").apply();
                updateButtons();
                Toast.makeText(this, "HD kann am Panel nicht abgespielt werden – zurück auf SD.",
                        Toast.LENGTH_LONG).show();
            }
            playCandidate();
            return;
        }
        // Alle Varianten gescheitert: Standbilder zeigen, später von vorne probieren
        startSnapFallback();
        candIdx = firstSubIdx;
        String hint = reason.contains("CONNECTION") || reason.contains("TIMEOUT")
                ? "RTSP-Port nicht erreichbar."
                : reason.contains("BAD_HTTP_STATUS") || reason.contains("AUTH") || reason.contains("NOT_FOUND")
                ? "Kamera lehnt den Stream ab (Pfad/Zugangsdaten)."
                : "";
        showStatus("Kein Livebild (" + reason + ") – zeige Standbilder. " + hint
                + "\nTipp: Funktionierende RTSP-URL unter ⚙ → Kamera → Erweitert eintragen.");
        handler.removeCallbacks(retry);
        handler.postDelayed(retry, 15000);
    }

    private void stopLive() {
        handler.removeCallbacks(retry);
        handler.removeCallbacks(stallCheck);
        handler.removeCallbacks(firstFrameTimeout);
        if (player != null) {
            player.release();
            player = null;
        }
        playerView.setPlayer(null);
        if (vlcPlayer != null) {
            org.videolan.libvlc.MediaPlayer mp = vlcPlayer;
            vlcPlayer = null;   // Events des alten Players ignorieren
            try {
                mp.stop();
                mp.detachViews();
                mp.release();
            } catch (Throwable ignored) {
            }
        }
    }

    private void scheduleRetry(String msg) {
        showStatus(msg);
        handler.removeCallbacks(stallCheck);
        handler.removeCallbacks(firstFrameTimeout);
        handler.removeCallbacks(retry);
        handler.postDelayed(retry, 3000);
    }

    private void applyZoom() {
        playerView.setResizeMode(Prefs.zoom(this)
                ? AspectRatioFrameLayout.RESIZE_MODE_ZOOM
                : AspectRatioFrameLayout.RESIZE_MODE_FIT);
        if (vlcPlayer != null) {
            vlcPlayer.setVideoScale(Prefs.zoom(this)
                    ? org.videolan.libvlc.MediaPlayer.ScaleType.SURFACE_FIT_SCREEN
                    : org.videolan.libvlc.MediaPlayer.ScaleType.SURFACE_BEST_FIT);
        }
    }

    // ------------------------------------------------------------ Kamera-Befehle

    private ReolinkApi api() {
        if (camApi == null) camApi = cam != null ? ReolinkApi.from(cam) : ReolinkApi.from(this);
        return camApi;
    }

    // ------------------------------------------------------------ Scheinwerfer

    /**
     * Fragt die Kamera, ob sie Scheinwerfer und Sirene hat, und blendet die Knöpfe
     * entsprechend ein – unabhängig davon, ob die Kamera als Türklingel markiert ist.
     */
    private void probeCapabilities() {
        // Türklingel: kein Scheinwerfer, keine Sirene, kein Schwenken – Knöpfe bleiben aus
        if (cam == null || cam.doorbell) return;
        final ReolinkApi a = api();
        final String camId = cam.id;
        executor.execute(new Runnable() {
            @Override public void run() {
                // null = unbekannt (Kamera offline) -> Anzeige nicht ändern
                Boolean light = null, lightState = null, siren = null;
                try {
                    lightState = a.whiteLed();
                    light = true;
                } catch (ReolinkApi.ApiException e) {
                    light = false;
                } catch (Exception ignored) {
                }
                try {
                    siren = a.hasSiren();
                } catch (Exception ignored) {
                }
                final Boolean fLight = light, fState = lightState, fSiren = siren;
                runOnUiThread(new Runnable() {
                    @Override public void run() {
                        if (cam == null || !camId.equals(cam.id) || gridMode || isDestroyed()) return;
                        if (fLight != null) btnLight.setVisibility(fLight ? View.VISIBLE : View.GONE);
                        if (fState != null) { lightOn = fState; updateLight(); }
                        if (fSiren != null) btnSiren.setVisibility(fSiren ? View.VISIBLE : View.GONE);
                    }
                });
            }
        });
    }

    private void queryLight() {
        if (cam == null) return;
        final ReolinkApi a = api();
        final String camId = cam.id;
        executor.execute(new Runnable() {
            @Override public void run() {
                try {
                    final boolean on = a.whiteLed();
                    runOnUiThread(new Runnable() {
                        @Override public void run() {
                            if (cam != null && camId.equals(cam.id)) { lightOn = on; updateLight(); }
                        }
                    });
                } catch (Exception ignored) {
                    // Kamera ohne Scheinwerfer oder offline – Knopf bleibt aus
                }
            }
        });
    }

    private void setLight(final boolean on) {
        lightOn = on;   // sofort anzeigen
        updateLight();
        final ReolinkApi a = api();
        executor.execute(new Runnable() {
            @Override public void run() {
                try {
                    a.setWhiteLed(on);
                } catch (final Exception e) {
                    runOnUiThread(new Runnable() {
                        @Override public void run() {
                            if (isDestroyed()) return;
                            lightOn = !on;
                            updateLight();
                            Toast.makeText(MainActivity.this, "Scheinwerfer: " + e.getMessage(),
                                    Toast.LENGTH_LONG).show();
                        }
                    });
                }
            }
        });
    }

    private void updateLight() {
        if (callState != CALL_NONE) updateCallUi();
        if (lightOn) {
            btnLight.setBackgroundResource(R.drawable.fab_light_on);
            btnLight.setImageTintList(ColorStateList.valueOf(0xFF000000));
        } else {
            btnLight.setBackgroundResource(R.drawable.fab_dark);
            btnLight.setImageTintList(ColorStateList.valueOf(getColor(R.color.text)));
        }
    }

    // ------------------------------------------------------------ PTZ

    private void setPtzVisible(boolean show) {
        if (!show) {
            dpad.reset();
            if (ptzMoving) ptz(null);
        }
        ptzPanel.setVisibility(show ? View.VISIBLE : View.GONE);
        btnPtz.setActivated(show);
        if (show) {
            setControls(true);
            handler.removeCallbacks(hideControls);   // Bedienung bleibt offen, solange PTZ aktiv
        } else if (controls.getVisibility() == View.VISIBLE) {
            showControls();
        }
    }

    /** op == null -> Stopp. */
    private void ptz(String op) {
        final String cmd = op == null ? "Stop" : op;
        ptzMoving = op != null;
        final ReolinkApi a = api();
        final int speed = Prefs.ptzSpeed(this);
        executor.execute(new Runnable() {
            @Override public void run() {
                try {
                    a.ptz(cmd, speed);
                } catch (final Exception e) {
                    if ("Stop".equals(cmd)) {
                        try { a.ptz("Stop", speed); } catch (Exception ignored) {}   // zweiter Versuch
                    }
                    runOnUiThread(new Runnable() {
                        @Override public void run() {
                            if (!ptzErrorShown && !isDestroyed()) {
                                ptzErrorShown = true;
                                Toast.makeText(MainActivity.this, "Steuerung: " + e.getMessage(),
                                        Toast.LENGTH_LONG).show();
                            }
                        }
                    });
                }
            }
        });
    }

    /** Knopf, der einen Befehl sendet, solange er gedrückt ist (Zoom). */
    @SuppressLint("ClickableViewAccessibility")
    private void holdButton(View b, final String op) {
        b.setOnTouchListener(new View.OnTouchListener() {
            @Override public boolean onTouch(View v, MotionEvent e) {
                switch (e.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        v.setPressed(true);
                        ptz(op);
                        return true;
                    case MotionEvent.ACTION_UP:
                    case MotionEvent.ACTION_CANCEL:
                        v.setPressed(false);
                        ptz(null);
                        return true;
                    default:
                        return true;
                }
            }
        });
    }

    // ------------------------------------------------------------ Klingel-Oberfläche

    private void consumeRingPending() {
        if (!ringPending) return;
        ringPending = false;
        enterRingMode(ringPendingCam);
    }

    /** Es klingelt: Anruf-Bildschirm mit Annehmen / Lautsprecher / Auflegen. */
    private void enterRingMode(String camId) {
        Cam c = Prefs.camera(this, camId);
        if (c == null) return;
        if (callState == CALL_ACTIVE && camId.equals(ringCamId)) return;   // läuft schon ein Gespräch
        if (callState == CALL_NONE) callSpeaker = true;   // Ton der Klingel sofort hören
        callState = CALL_RINGING;
        ringCamId = camId;
        tvCallName.setText(c.displayName());
        buildCallCards(c);
        handler.removeCallbacks(hideControls);
        handler.removeCallbacks(callTimeout);
        restartRingCountdown();
        callControls.setVisibility(View.VISIBLE);
        callLayoutDirty = true;
        updateCallUi();
        applyVolume();
        motionBadge.setVisibility(View.GONE);
        setControls(true);
    }

    private void restartRingCountdown() {
        handler.removeCallbacks(ringTimeout);
        handler.postDelayed(ringTimeout, RING_CLOSE_MS);
        hangupRing.start(RING_CLOSE_MS);
    }

    /** Annehmen: Countdown stoppt; freihändig = Mikrofon gleich offen, sonst Mikrofon-Knopf halten. */
    private void answerCall() {
        if (callState != CALL_RINGING) return;
        callState = CALL_ACTIVE;
        handler.removeCallbacks(ringTimeout);
        hangupRing.stop();
        handler.removeCallbacks(callTimeout);
        handler.postDelayed(callTimeout, CALL_END_MS);
        callSpeaker = true;
        if ("toggle".equals(Prefs.talkMode(this))) {
            callMode.enter();   // Android-Anrufmodus: Echounterdrückung auf dem Lautsprecher
            talkDown();
        }
        applyVolume();
        updateCallUi();
        scheduleCallControlsHide();
    }

    /** Auflegen / Gespräch beenden – zurück zur vorherigen Ansicht. */
    private void endCall() {
        if (callState == CALL_NONE) return;
        boolean back = returnToGrid;
        boolean other = backToOtherApp;
        backToOtherApp = false;
        resetCallState();
        MotionService.cancelRingNotification(this);
        applyVolume();
        updateButtons();
        showControls();
        resetSleepTimer();
        if (back) showGrid();
        // Klingel kam über einer anderen App: dorthin zurückkehren
        if (other) moveTaskToBack(true);
    }

    private void resetCallState() {
        handler.removeCallbacks(ringTimeout);
        handler.removeCallbacks(callTimeout);
        handler.removeCallbacks(hideCallControls);
        if (callState != CALL_NONE) closeTalk();
        callState = CALL_NONE;
        ringCamId = null;
        ringAudioUntil = 0;
        callMode.leave();
        hangupRing.stop();
        callScreen.setVisibility(View.GONE);
        setVideoInsets(0, 0, 0, 0);
    }

    /**
     * Ordnet den Anruf-Bildschirm je nach Format an:
     * quadratisch – Video vollflächig, Bedienung darüber (blendet im Gespräch aus);
     * Querformat – Video links, Bedienung als schwarze Spalte rechts;
     * Hochformat – Video zwischen Namensleiste und Bedienung, nichts verdeckt.
     */
    private void layoutCall() {
        if (callState == CALL_NONE) return;
        int w = callScreen.getWidth(), h = callScreen.getHeight();
        if (w == 0 || h == 0) return;
        callLayoutDirty = false;
        float d = getResources().getDisplayMetrics().density;
        View top = findViewById(R.id.callTop);
        LinearLayout ctl = (LinearLayout) callControls;
        FrameLayout.LayoutParams cp = (FrameLayout.LayoutParams) ctl.getLayoutParams();
        FrameLayout.LayoutParams tp = (FrameLayout.LayoutParams) top.getLayoutParams();
        int topH = Math.round(60 * d);
        int shape = w > h * 1.25f ? 1 : h > w * 1.25f ? 2 : 0;
        callShape = shape;
        int cardSize = Math.round(58 * d);
        if (shape == 1) {
            int col = Math.min(Math.max(Math.round(270 * d), Math.round(w * 0.34f)), Math.round(w * 0.5f));
            cp.width = col;
            cp.height = FrameLayout.LayoutParams.MATCH_PARENT;
            cp.gravity = android.view.Gravity.END | android.view.Gravity.TOP;
            ctl.setGravity(android.view.Gravity.BOTTOM);
            ctl.setBackgroundColor(0xFF000000);
            tp.width = w - col;
            tp.gravity = android.view.Gravity.START | android.view.Gravity.TOP;
            // Schnellknöpfe müssen in die Spalte passen
            int n = Math.max(1, callCards.getChildCount());
            cardSize = Math.min(cardSize, (col - Math.round(16 * d) * n) / n);
            setVideoInsets(0, topH, col, 0);
        } else {
            cp.width = FrameLayout.LayoutParams.MATCH_PARENT;
            cp.height = FrameLayout.LayoutParams.WRAP_CONTENT;
            cp.gravity = android.view.Gravity.BOTTOM;
            ctl.setGravity(android.view.Gravity.NO_GRAVITY);
            tp.width = FrameLayout.LayoutParams.MATCH_PARENT;
            tp.gravity = android.view.Gravity.TOP;
            if (shape == 2) {
                ctl.setBackgroundColor(0xFF000000);
                callControls.setVisibility(View.VISIBLE);
                handler.removeCallbacks(hideCallControls);
                ctl.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY),
                        View.MeasureSpec.makeMeasureSpec(h, View.MeasureSpec.AT_MOST));
                setVideoInsets(0, topH, 0, ctl.getMeasuredHeight());
            } else {
                ctl.setBackgroundColor(0x00000000);   // quadratisch: Video unter der Bedienung wie im Original
                setVideoInsets(0, 0, 0, 0);
            }
        }
        for (int i = 0; i < callCards.getChildCount(); i++) {
            View c = callCards.getChildAt(i);
            LinearLayout.LayoutParams lp = (LinearLayout.LayoutParams) c.getLayoutParams();
            lp.width = lp.height = cardSize;
            c.setLayoutParams(lp);
        }
        if (shape == 1) {
            ((LinearLayout.LayoutParams) callCards.getLayoutParams()).bottomMargin = Math.round(24 * d);
        }
        ctl.setLayoutParams(cp);
        top.setLayoutParams(tp);
    }

    /** Video (Player, VLC, Standbild) auf einen Bereich begrenzen – 0 = vollflächig. */
    private int[] videoInsets = {0, 0, 0, 0};

    private void setVideoInsets(int l, int t, int r, int b) {
        if (videoInsets[0] == l && videoInsets[1] == t && videoInsets[2] == r && videoInsets[3] == b) return;
        videoInsets = new int[]{l, t, r, b};
        for (View v : new View[]{playerView, vlcLayout, snapView}) {
            FrameLayout.LayoutParams lp = (FrameLayout.LayoutParams) v.getLayoutParams();
            lp.setMargins(l, t, r, b);
            v.setLayoutParams(lp);
        }
    }

    private void scheduleCallControlsHide() {
        handler.removeCallbacks(hideCallControls);
        if (callState != CALL_NONE) callControls.setVisibility(View.VISIBLE);
        if (callState == CALL_ACTIVE && callShape == 0) handler.postDelayed(hideCallControls, HIDE_AFTER_ANSWER_MS);
    }

    /** Knöpfe und Beschriftungen je nach Zustand (Klingeln / Gespräch). */
    private void updateCallUi() {
        if (callScreen == null) return;
        boolean ringing = callState == CALL_RINGING;
        boolean hold = !"toggle".equals(Prefs.talkMode(this));
        boolean canTalk = talkAllowed();
        findViewById(R.id.answerBox).setVisibility(canTalk ? View.VISIBLE : View.GONE);
        if (ringing) {
            btnAnswer.setImageResource(R.drawable.ic_call);
            btnAnswer.setBackgroundResource(R.drawable.call_answer);
            btnAnswer.setImageTintList(ColorStateList.valueOf(0xFFFFFFFF));
            tvAnswer.setText("Annehmen");
            tvHangup.setText("Auflegen");
        } else {
            btnAnswer.setImageResource(talking ? R.drawable.ic_mic : R.drawable.ic_mic_off);
            btnAnswer.setBackgroundResource(talking ? R.drawable.call_answer : R.drawable.call_speaker);
            btnAnswer.setImageTintList(ColorStateList.valueOf(0xFFFFFFFF));
            tvAnswer.setText(hold && !talking ? "Halten" : "Mikrofon");
            tvHangup.setText("Beenden");
        }
        btnSpeaker.setImageResource(callSpeaker ? R.drawable.ic_volume_on : R.drawable.ic_volume_off);
        btnSpeaker.setBackgroundResource(callSpeaker ? R.drawable.call_speaker_on : R.drawable.call_speaker);
        btnSpeaker.setImageTintList(ColorStateList.valueOf(callSpeaker ? 0xFF000000 : 0xFFFFFFFF));
        btnHangup.setImageTintList(ColorStateList.valueOf(0xFF000000));
        tvMicChip.setVisibility(talking ? View.VISIBLE : View.GONE);
        if (cardLight != null) {
            cardLight.setBackgroundResource(lightOn ? R.drawable.card_light_on : R.drawable.card_round);
            cardLight.setImageTintList(ColorStateList.valueOf(lightOn ? 0xFF000000 : 0xFFFFFFFF));
        }
    }

    /** Runde Schnellknöpfe über den Anrufknöpfen: Schloss, Scheinwerfer, Webhooks. */
    private void buildCallCards(Cam c) {
        callCards.removeAllViews();
        cardLock = null;
        cardLight = null;
        if (c.hasLock()) {
            cardLock = callCard(R.drawable.ic_lock, "Tür öffnen");
            cardLock.setOnClickListener(new View.OnClickListener() {
                @Override public void onClick(View v) { openLock(); }
            });
        }
        if (!c.doorbell && btnLight.getVisibility() == View.VISIBLE) {
            cardLight = callCard(R.drawable.ic_light, "Licht");
            cardLight.setOnClickListener(new View.OnClickListener() {
                @Override public void onClick(View v) { setLight(!lightOn); }
            });
        }
        int n = 0;
        for (final Webhook w : Prefs.webhooks(this)) {
            if (!(w.camId == null || w.camId.isEmpty() || w.camId.equals(c.id))) continue;
            if (++n > 3) break;   // Platz auf dem kleinen Bildschirm
            ImageButton b = callCard(Icons.res(w.icon), w.name);
            b.setOnClickListener(new View.OnClickListener() {
                @Override public void onClick(View v) { runWebhook(w); }
            });
        }
    }

    private ImageButton callCard(int icon, String desc) {
        ImageButton b = new ImageButton(this);
        b.setImageResource(icon);
        b.setBackgroundResource(R.drawable.card_round);
        b.setImageTintList(ColorStateList.valueOf(0xFFFFFFFF));
        b.setScaleType(android.widget.ImageView.ScaleType.CENTER);
        b.setContentDescription(desc);
        float d = getResources().getDisplayMetrics().density;
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(Math.round(58 * d), Math.round(58 * d));
        lp.leftMargin = lp.rightMargin = Math.round(8 * d);
        callCards.addView(b, lp);
        return b;
    }

    private void toggleSound() {
        // Antippen schaltet um, was gerade zu hören ist (auch den Klingel-Ton)
        boolean nowOn = audioOn();
        handler.removeCallbacks(ringAudioEnd);
        ringAudioUntil = 0;
        Prefs.sp(this).edit().putBoolean("muted", nowOn).apply();
        applyVolume();
        updateButtons();
    }

    // ------------------------------------------------------------ Türschloss

    private void openLock() {
        final Cam c = callState != CALL_NONE && ringCamId != null ? Prefs.camera(this, ringCamId) : cam;
        if (c == null || !c.hasLock()) return;
        handler.removeCallbacks(hideControls);
        if (c.lockConfirm) {
            new AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                    .setTitle("Tür öffnen?")
                    .setMessage(c.displayName())
                    .setPositiveButton("Öffnen", new DialogInterface.OnClickListener() {
                        @Override public void onClick(DialogInterface d, int which) { doOpenLock(c); }
                    })
                    .setNegativeButton("Abbrechen", null)
                    .setOnDismissListener(new DialogInterface.OnDismissListener() {
                        @Override public void onDismiss(DialogInterface dialog) { Ui.hideBars(MainActivity.this); }
                    })
                    .show();
        } else {
            doOpenLock(c);
        }
    }

    private void doOpenLock(final Cam c) {
        Toast.makeText(this, "Tür wird geöffnet…", Toast.LENGTH_SHORT).show();
        hookExecutor.execute(new Runnable() {
            @Override public void run() {
                String msg;
                boolean ok = false;
                try {
                    int code = Webhook.call(c.lockUrl, c.lockMethod, c.lockBody);
                    ok = code >= 200 && code < 300;
                    msg = ok ? "✓ Tür geöffnet" : "⚠ Schloss: " + Webhook.describe(code);
                } catch (Exception e) {
                    msg = "⚠ Schloss nicht erreichbar: " + e.getMessage();
                }
                final String m = msg;
                final boolean good = ok;
                runOnUiThread(new Runnable() {
                    @Override public void run() {
                        if (isDestroyed()) return;
                        Toast.makeText(MainActivity.this, m, Toast.LENGTH_LONG).show();
                        if (good) flashOpened();
                    }
                });
            }
        });
    }

    /** Kurz zeigen, dass geöffnet wurde (Schloss offen, blau gefüllt). */
    private void flashOpened() {
        btnLock.setImageResource(R.drawable.ic_lock_open);
        btnLock.setBackgroundResource(R.drawable.fab_open_on);
        btnLock.setImageTintList(ColorStateList.valueOf(0xFF000000));
        if (cardLock != null) {
            cardLock.setImageResource(R.drawable.ic_lock_open);
            cardLock.setBackgroundResource(R.drawable.card_round_on);
            cardLock.setImageTintList(ColorStateList.valueOf(0xFF000000));
        }
        handler.postDelayed(new Runnable() {
            @Override public void run() {
                btnLock.setImageResource(R.drawable.ic_lock);
                btnLock.setBackgroundResource(R.drawable.fab_dark);
                btnLock.setImageTintList(ColorStateList.valueOf(getColor(R.color.text)));
                if (cardLock != null) {
                    cardLock.setImageResource(R.drawable.ic_lock);
                    cardLock.setBackgroundResource(R.drawable.card_round);
                    cardLock.setImageTintList(ColorStateList.valueOf(0xFFFFFFFF));
                }
            }
        }, 4000);
    }

    // ------------------------------------------------------------ Webhook-Knöpfe

    /** Knöpfe rechts: passende Webhooks (alle Kameras bzw. diese Kamera), max. 3 sichtbar. */
    private void buildWebhookButtons() {
        webhookPanel.removeAllViews();
        final List<Webhook> show = new ArrayList<>();
        for (Webhook w : Prefs.webhooks(this)) {
            boolean forAll = w.camId == null || w.camId.isEmpty();
            boolean forThis = !gridMode && cam != null && cam.id.equals(w.camId);
            if (forAll || forThis) show.add(w);
        }
        int n = show.size();
        int direct = n > 3 ? 2 : n;
        for (int i = 0; i < direct; i++) addHookButton(show.get(i));
        if (n > 3) {
            ImageButton more = hookButton(R.drawable.ic_more, "Weitere Knöpfe");
            more.setOnClickListener(new View.OnClickListener() {
                @Override public void onClick(View v) { pickWebhook(show); }
            });
        }
    }

    private ImageButton hookButton(int icon, String desc) {
        ImageButton b = new ImageButton(this);
        b.setImageResource(icon);
        b.setBackgroundResource(R.drawable.fab_dark);
        b.setImageTintList(ColorStateList.valueOf(getColor(R.color.text)));
        b.setScaleType(android.widget.ImageView.ScaleType.CENTER);
        b.setContentDescription(desc);
        int size = Math.round(52 * getResources().getDisplayMetrics().density);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(size, size);
        lp.bottomMargin = Math.round(8 * getResources().getDisplayMetrics().density);
        webhookPanel.addView(b, lp);
        return b;
    }

    private void addHookButton(final Webhook w) {
        ImageButton b = hookButton(Icons.res(w.icon), w.name);
        b.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { runWebhook(w); }
        });
        b.setOnLongClickListener(new View.OnLongClickListener() {
            @Override public boolean onLongClick(View v) {
                Toast.makeText(MainActivity.this, w.name, Toast.LENGTH_SHORT).show();
                return true;
            }
        });
    }

    private void pickWebhook(final List<Webhook> list) {
        handler.removeCallbacks(hideControls);
        String[] names = new String[list.size()];
        for (int i = 0; i < names.length; i++) names[i] = list.get(i).name;
        new AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                .setTitle("Webhook auslösen")
                .setItems(names, new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int which) { runWebhook(list.get(which)); }
                })
                .setOnDismissListener(new DialogInterface.OnDismissListener() {
                    @Override public void onDismiss(DialogInterface dialog) { Ui.hideBars(MainActivity.this); showControls(); }
                })
                .show();
    }

    private void runWebhook(final Webhook w) {
        showControls();
        if (w.confirm) {
            new AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                    .setTitle(w.name + " auslösen?")
                    .setPositiveButton("Auslösen", new DialogInterface.OnClickListener() {
                        @Override public void onClick(DialogInterface d, int which) { doWebhook(w); }
                    })
                    .setNegativeButton("Abbrechen", null)
                    .setOnDismissListener(new DialogInterface.OnDismissListener() {
                        @Override public void onDismiss(DialogInterface dialog) { Ui.hideBars(MainActivity.this); }
                    })
                    .show();
        } else {
            doWebhook(w);
        }
    }

    private void doWebhook(final Webhook w) {
        hookExecutor.execute(new Runnable() {
            @Override public void run() {
                String msg;
                try {
                    int code = Webhook.call(w.url, w.method, w.body);
                    msg = (code >= 200 && code < 300 ? "✓ " : "⚠ ") + w.name + ": " + Webhook.describe(code);
                } catch (Exception e) {
                    msg = "⚠ " + w.name + " nicht erreichbar: " + e.getMessage();
                }
                final String m = msg;
                runOnUiThread(new Runnable() {
                    @Override public void run() {
                        if (!isDestroyed()) Toast.makeText(MainActivity.this, m, Toast.LENGTH_SHORT).show();
                    }
                });
            }
        });
    }

    // ------------------------------------------------------------ Gegensprechen

    private boolean talkAllowed() {
        if (gridMode || cam == null) return false;
        Boolean ok = TALK_SUPPORT.get(cam.id);
        return ok == null || ok;
    }

    /** Fragt einmal pro Kamera per Baichuan (Port 9000) nach, ob sie Sprechen unterstützt. */
    private void probeTalk() {
        if (cam == null || TALK_SUPPORT.containsKey(cam.id)) {
            setControls(controls.getVisibility() == View.VISIBLE);
            return;
        }
        final Cam c = cam;
        talkExecutor.execute(new Runnable() {
            @Override public void run() {
                Boolean ok;
                try {
                    String fmt = io.github.patrick11994.reolinkdoorbell.baichuan.BaichuanTalk
                            .probe(c.host.trim(), 9000, c.user.trim(), c.pass, 0);
                    ok = fmt != null;
                } catch (Exception e) {
                    ok = null;   // nicht erreichbar – Knopf zeigen, Fehler erst beim Sprechen melden
                }
                final Boolean result = ok;
                runOnUiThread(new Runnable() {
                    @Override public void run() {
                        if (result != null) TALK_SUPPORT.put(c.id, result);
                        if (!isDestroyed()) setControls(controls.getVisibility() == View.VISIBLE);
                    }
                });
            }
        });
    }

    private boolean hasMicPermission() {
        return checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)
                == android.content.pm.PackageManager.PERMISSION_GRANTED;
    }

    /** Mikrofon öffnen und zur Kamera sprechen. */
    private void talkDown() {
        if (cam == null) return;
        if (!hasMicPermission()) {
            requestPermissions(new String[]{android.Manifest.permission.RECORD_AUDIO}, REQ_MIC);
            return;
        }
        handler.removeCallbacks(talkIdleClose);
        handler.removeCallbacks(hideControls);
        if (talk == null) {
            final String camId = cam.id;
            talk = new io.github.patrick11994.reolinkdoorbell.baichuan.BaichuanTalk(
                    cam.host.trim(), 9000, cam.user.trim(), cam.pass, 0,
                    new io.github.patrick11994.reolinkdoorbell.baichuan.BaichuanTalk.Listener() {
                        @Override public void onTalkState(final String state) {
                            runOnUiThread(new Runnable() {
                                @Override public void run() { handleTalkState(camId, state); }
                            });
                        }
                    });
            talk.start();   // sendet Stille, bis das Mikrofon Ton liefert
            tvTalk.setText("Verbinde…");
        }
        if (mic == null) {
            mic = new io.github.patrick11994.reolinkdoorbell.MicCapture(talk, Prefs.micSource(this), "Automatic", false,
                    new io.github.patrick11994.reolinkdoorbell.MicCapture.Listener() {
                        @Override public void onMicState(final String state) {
                            if (state.startsWith("live")) return;
                            runOnUiThread(new Runnable() {
                                @Override public void run() {
                                    Toast.makeText(MainActivity.this, "Mikrofon: " + state, Toast.LENGTH_LONG).show();
                                }
                            });
                        }
                    });
        }
        talking = true;
        // Kameraton aus, damit die Kamera sich nicht selbst hört – außer im freihändigen Gespräch
        // (dort übernimmt der Android-Anrufmodus die Echounterdrückung)
        if (!(callState == CALL_ACTIVE && "toggle".equals(Prefs.talkMode(this)))) muteLive(true);
        updateTalkUi();
    }

    /** Mikrofon schließen; die Sitzung bleibt kurz offen, damit der nächste Druck sofort klappt. */
    private void talkUp() {
        if (!talking) return;
        talking = false;
        final io.github.patrick11994.reolinkdoorbell.MicCapture m = mic;
        mic = null;
        if (m != null) {
            talkExecutor.execute(new Runnable() {
                @Override public void run() { m.release(); }
            });
        }
        if (talk != null) talk.clear();
        muteLive(false);
        updateTalkUi();
        handler.removeCallbacks(talkIdleClose);
        if (talk != null && callState == CALL_NONE) handler.postDelayed(talkIdleClose, TALK_IDLE_CLOSE_MS);
        showControls();
        scheduleCallControlsHide();
    }

    /** Gespräch ganz beenden (Kamera-Lautsprecher wieder frei). */
    private void closeTalk() {
        handler.removeCallbacks(talkIdleClose);
        if (talking) {
            talking = false;
            muteLive(false);
        }
        final io.github.patrick11994.reolinkdoorbell.MicCapture m = mic;
        final io.github.patrick11994.reolinkdoorbell.baichuan.BaichuanTalk t = talk;
        mic = null;
        talk = null;
        if (m != null || t != null) {
            talkExecutor.execute(new Runnable() {
                @Override public void run() {
                    if (m != null) m.release();
                    if (t != null) t.stop();
                }
            });
        }
        updateTalkUi();
    }

    private void handleTalkState(String camId, String state) {
        if (isDestroyed()) return;
        if ("open".equals(state)) {
            updateTalkUi();
            return;
        }
        if (state.startsWith("talk refused")) {
            TALK_SUPPORT.put(camId, false);
            Toast.makeText(this, "Diese Kamera unterstützt Sprechen über die App nicht.", Toast.LENGTH_LONG).show();
            closeTalk();
            setControls(controls.getVisibility() == View.VISIBLE);
        } else if (state.startsWith("talk failed") || state.startsWith("talk ended")) {
            String why = state.substring(state.indexOf(':') + 1).trim();
            Toast.makeText(this, "Gegensprechen beendet: " + why, Toast.LENGTH_LONG).show();
            closeTalk();
        }
    }

    private void updateTalkUi() {
        updateCallUi();
        if (talking) {
            btnTalk.setBackgroundResource(R.drawable.fab_talk_on);
            btnTalk.setImageTintList(ColorStateList.valueOf(0xFF000000));
            tvTalk.setText("Sprechen…");
        } else {
            btnTalk.setBackgroundResource(R.drawable.fab_dark);
            btnTalk.setImageTintList(ColorStateList.valueOf(getColor(R.color.text)));
            tvTalk.setText("toggle".equals(Prefs.talkMode(this)) ? "Sprechen" : "Halten");
        }
        setControls(controls.getVisibility() == View.VISIBLE);
    }

    /** Kameraton während des Sprechens stumm (verhindert Rückkopplung). */
    private void muteLive(boolean mute) {
        float vol = mute || !audioOn() ? 0f : 1f;
        if (player != null) player.setVolume(vol);
        if (vlcPlayer != null) vlcPlayer.setVolume(vol > 0 ? 100 : 0);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQ_MIC) return;
        if (grantResults.length > 0 && grantResults[0] == android.content.pm.PackageManager.PERMISSION_GRANTED) {
            Toast.makeText(this, "Mikrofon erlaubt – jetzt Sprechen-Knopf benutzen.", Toast.LENGTH_SHORT).show();
        } else {
            Toast.makeText(this, "Ohne Mikrofon-Berechtigung ist kein Gegensprechen möglich.", Toast.LENGTH_LONG).show();
        }
    }

    // ------------------------------------------------------------ Sirene

    private void confirmSiren() {
        handler.removeCallbacks(hideControls);
        AlertDialog d = new AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                .setTitle("Sirene auslösen?")
                .setMessage("Die Sirene der Kamera ertönt für bis zu "
                        + Prefs.sirenSeconds(this) + " Sekunden. Erneut tippen schaltet sie sofort ab.")
                .setPositiveButton("Auslösen", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface dialog, int which) { setSiren(true); }
                })
                .setNegativeButton("Abbrechen", null)
                .setOnDismissListener(new DialogInterface.OnDismissListener() {
                    @Override public void onDismiss(DialogInterface dialog) {
                        Ui.hideBars(MainActivity.this);
                        showControls();
                    }
                })
                .create();
        d.show();
    }

    private void setSiren(final boolean on) {
        if (sirenBusy && on) return;
        sirenBusy = true;
        handler.removeCallbacks(sirenAutoOff);
        final ReolinkApi a = api();
        if (!on) {
            // UI sofort zurücksetzen, Befehl läuft im Hintergrund
            sirenOn = false;
            updateSiren();
        }
        executor.execute(new Runnable() {
            @Override public void run() {
                Exception err = null;
                try {
                    a.siren(on);
                } catch (Exception e) {
                    err = e;
                }
                final Exception error = err;
                runOnUiThread(new Runnable() {
                    @Override public void run() {
                        sirenBusy = false;
                        if (isDestroyed()) return;
                        if (error != null) {
                            Toast.makeText(MainActivity.this, "Sirene: " + error.getMessage(),
                                    Toast.LENGTH_LONG).show();
                            if (on) { sirenOn = false; updateSiren(); }
                            return;
                        }
                        if (on) {
                            sirenOn = true;
                            updateSiren();
                            handler.postDelayed(sirenAutoOff,
                                    Math.max(5, Prefs.sirenSeconds(MainActivity.this)) * 1000L);
                        }
                    }
                });
            }
        });
    }

    private void updateSiren() {
        if (sirenOn) {
            btnSiren.setBackgroundResource(R.drawable.fab_siren_on);
            btnSiren.setImageTintList(ColorStateList.valueOf(0xFF000000));
        } else {
            btnSiren.setBackgroundResource(R.drawable.fab_dark);
            btnSiren.setImageTintList(ColorStateList.valueOf(getColor(R.color.text)));
        }
        setControls(controls.getVisibility() == View.VISIBLE);
        updateKeepOn();
    }

    // ------------------------------------------------------------ Bildschirm-Timeout

    /** -1 = System regelt das Ausschalten, 0 = nie, sonst Millisekunden. */
    private int effectiveTimeoutMs() {
        int t = Prefs.screenTimeout(this);
        if (t == 0) return 0;
        if (t > 0) return t * 1000;
        return -1;
    }

    private void resetSleepTimer() {
        handler.removeCallbacks(sleepRunnable);
        if (!started) return;
        int ms = effectiveTimeoutMs();
        if (ms > 0 && !screenReleased) handler.postDelayed(sleepRunnable, ms);
        updateKeepOn();
    }

    /** Display nach dem Timeout wirklich ausschalten. */
    private void goToSleep() {
        if (!started) return;
        // Nicht während Bewegung, Sirene oder Schwenken
        if (MotionService.motionActive || sirenOn || talk != null || callState != CALL_NONE
                || ptzPanel.getVisibility() == View.VISIBLE) {
            resetSleepTimer();
            return;
        }
        screenReleased = true;
        updateKeepOn();
        DevicePolicyManager dpm = (DevicePolicyManager) getSystemService(DEVICE_POLICY_SERVICE);
        ComponentName admin = new ComponentName(this, AdminReceiver.class);
        if (dpm != null && dpm.isAdminActive(admin)) {
            // sofort aus – Bewegung, Klingel oder Näherungssensor schalten wieder ein
            try { dpm.lockNow(); } catch (SecurityException ignored) {}
        }
        // ohne Geräteadministrator schaltet Android nach seinem eigenen Timeout ab
    }

    @Override
    public boolean dispatchTouchEvent(MotionEvent ev) {
        if (ev.getActionMasked() == MotionEvent.ACTION_DOWN) {
            if (screenReleased) {
                screenReleased = false;
                updateKeepOn();
            }
            resetSleepTimer();
            if (callState == CALL_RINGING) {
                restartRingCountdown();   // Berührung startet die Zeit bis zum Schließen neu
            } else if (callState == CALL_ACTIVE && callShape == 0 && callControls.getVisibility() != View.VISIBLE) {
                // Im Gespräch: Antippen holt die Bedienung zurück
                callControls.setVisibility(View.VISIBLE);
                handler.removeCallbacks(hideCallControls);
                handler.postDelayed(hideCallControls, 4000);
                return true;
            } else if (callState == CALL_ACTIVE && callShape == 0) {
                handler.removeCallbacks(hideCallControls);
                handler.postDelayed(hideCallControls, 4000);
            }
        }
        return super.dispatchTouchEvent(ev);
    }

    // ------------------------------------------------------------ Ersatz-Standbilder

    /** Zeigt Standbilder über die HTTP-API, solange das RTSP-Livebild nicht lädt. */
    private void startSnapFallback() {
        if (snapRunning || cam == null || gridMode) return;
        snapRunning = true;
        final ReolinkApi a = ReolinkApi.from(cam);
        snapView.setScaleType(Prefs.zoom(this) ? android.widget.ImageView.ScaleType.CENTER_CROP
                : android.widget.ImageView.ScaleType.FIT_CENTER);
        snapThread = new Thread(new Runnable() {
            @Override public void run() {
                while (snapRunning) {
                    try {
                        byte[] jpg = a.snap(640, 360);
                        android.graphics.BitmapFactory.Options o = new android.graphics.BitmapFactory.Options();
                        o.inPreferredConfig = android.graphics.Bitmap.Config.RGB_565;
                        o.inSampleSize = 1;
                        android.graphics.BitmapFactory.Options b = new android.graphics.BitmapFactory.Options();
                        b.inJustDecodeBounds = true;
                        android.graphics.BitmapFactory.decodeByteArray(jpg, 0, jpg.length, b);
                        while (b.outWidth / (o.inSampleSize * 2) >= 640) o.inSampleSize *= 2;
                        final android.graphics.Bitmap bmp =
                                android.graphics.BitmapFactory.decodeByteArray(jpg, 0, jpg.length, o);
                        runOnUiThread(new Runnable() {
                            @Override public void run() {
                                if (!snapRunning || bmp == null) return;
                                snapView.setImageBitmap(bmp);
                                snapView.setVisibility(View.VISIBLE);
                            }
                        });
                        Thread.sleep(1000);
                    } catch (InterruptedException e) {
                        return;
                    } catch (Exception e) {
                        try { Thread.sleep(3000); } catch (InterruptedException ie) { return; }
                    }
                }
            }
        }, "snap-fallback");
        snapThread.start();
    }

    private void stopSnapFallback() {
        snapRunning = false;
        if (snapThread != null) snapThread.interrupt();
        snapThread = null;
        snapView.setVisibility(View.GONE);
        snapView.setImageBitmap(null);
    }

    // ------------------------------------------------------------ UI

    /** Bedienleiste + obere Knöpfe ein-/ausblenden (aktive Sirene bleibt immer sichtbar). */
    private void setControls(boolean show) {
        if (callState != CALL_NONE) {
            // Beim Läuten / im Gespräch nur der Anruf-Bildschirm
            controls.setVisibility(View.GONE);
            topLeft.setVisibility(View.GONE);
            sidePanel.setVisibility(View.GONE);
            talkPanel.setVisibility(View.GONE);
            webhookPanel.setVisibility(View.GONE);
            if (ptzPanel.getVisibility() == View.VISIBLE) setPtzVisible(false);
            callScreen.setVisibility(View.VISIBLE);
            return;
        }
        callScreen.setVisibility(View.GONE);
        if (gridMode) show = true;   // in der Übersicht immer bedienbar
        webhookPanel.setVisibility(show && webhookPanel.getChildCount() > 0 ? View.VISIBLE : View.GONE);
        controls.setVisibility(show ? View.VISIBLE : View.GONE);
        topLeft.setVisibility(show ? View.VISIBLE : View.GONE);
        sidePanel.setVisibility(show || sirenOn ? View.VISIBLE : View.GONE);
        talkPanel.setVisibility((show || talking) && talkAllowed() ? View.VISIBLE : View.GONE);
        if (!show && ptzPanel.getVisibility() == View.VISIBLE) setPtzVisible(false);
    }

    private void showStatus(String s) {
        statusText.setText(s);
        statusText.setVisibility(View.VISIBLE);
    }

    private void hideStatus() { statusText.setVisibility(View.GONE); }

    private void toggleControls() {
        if (controls.getVisibility() == View.VISIBLE) {
            handler.removeCallbacks(hideControls);
            setControls(false);
        } else {
            showControls();
        }
    }

    private void showControls() {
        setControls(true);
        handler.removeCallbacks(hideControls);
        if (ptzPanel.getVisibility() != View.VISIBLE && !gridMode && !talking) {
            handler.postDelayed(hideControls, CONTROLS_TIMEOUT_MS);
        }
    }

    /** Ton an: dauerhaft eingeschaltet oder gerade wegen Klingeln (1 Minute). */
    private boolean audioOn() {
        if (callState != CALL_NONE) return callSpeaker;
        return !Prefs.muted(this) || System.currentTimeMillis() < ringAudioUntil;
    }

    private void applyVolume() {
        muteLive(talking);
    }

    /** Es hat geläutet: Ton für 1 Minute einschalten (ändert die gespeicherte Einstellung nicht). */
    private void startRingAudio() {
        ringAudioUntil = System.currentTimeMillis() + RING_AUDIO_MS;
        handler.removeCallbacks(ringAudioEnd);
        handler.postDelayed(ringAudioEnd, RING_AUDIO_MS);
        applyVolume();
        updateButtons();
    }

    private void updateButtons() {
        boolean muted = !audioOn();
        if (callState != CALL_NONE) updateCallUi();
        btnSound.setImageResource(muted ? R.drawable.ic_volume_off : R.drawable.ic_volume_on);
        btnSound.setActivated(!muted);
        boolean hd = !"sub".equals(Prefs.liveStream(this));
        btnStream.setText(hd ? "HD" : "SD");
        btnStream.setActivated(hd);
        boolean fill = Prefs.zoom(this);
        btnZoom.setImageResource(fill ? R.drawable.ic_fit : R.drawable.ic_fill);
        btnZoom.setActivated(fill);
    }
}
