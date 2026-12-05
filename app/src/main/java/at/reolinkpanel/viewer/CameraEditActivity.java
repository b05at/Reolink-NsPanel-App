package at.reolinkpanel.viewer;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.os.Bundle;
import android.view.View;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.Toast;

import java.util.List;
import java.util.Locale;

/** Kamera bzw. Türklingel hinzufügen oder bearbeiten. */
public class CameraEditActivity extends Activity {

    public static final String EXTRA_ID = "camId";

    private EditText etName, etHost, etUser, etPass, etHttpPort, etRtspPort, etRtspPath, etLockUrl, etLockBody;
    private CheckBox cbHttps, cbDoorbell, cbWake, cbLockConfirm;
    private android.widget.RadioGroup rgLockMethod;
    private TextView tvTest;
    private Cam cam;
    private boolean isNew;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_camera_edit);

        etName = findViewById(R.id.etName);
        etHost = findViewById(R.id.etHost);
        etUser = findViewById(R.id.etUser);
        etPass = findViewById(R.id.etPass);
        // Augen-Knopf: Passwort ein-/ausblenden
        final android.widget.ImageButton btnShowPass = findViewById(R.id.btnShowPass);
        btnShowPass.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                boolean hidden = etPass.getTransformationMethod() instanceof android.text.method.PasswordTransformationMethod;
                int cursor = etPass.getSelectionEnd();
                etPass.setTransformationMethod(hidden ? null
                        : android.text.method.PasswordTransformationMethod.getInstance());
                if (cursor >= 0) etPass.setSelection(Math.min(cursor, etPass.length()));
                btnShowPass.setImageResource(hidden ? R.drawable.ic_visibility_off : R.drawable.ic_visibility);
                btnShowPass.setContentDescription(hidden ? "Passwort verbergen" : "Passwort anzeigen");
            }
        });
        etHttpPort = findViewById(R.id.etHttpPort);
        etRtspPort = findViewById(R.id.etRtspPort);
        etRtspPath = findViewById(R.id.etRtspPath);
        cbHttps = findViewById(R.id.cbHttps);
        cbDoorbell = findViewById(R.id.cbDoorbell);
        cbWake = findViewById(R.id.cbWake);
        tvTest = findViewById(R.id.tvTest);
        etLockUrl = findViewById(R.id.etLockUrl);
        etLockBody = findViewById(R.id.etLockBody);
        cbLockConfirm = findViewById(R.id.cbLockConfirm);
        rgLockMethod = findViewById(R.id.rgLockMethod);
        ((ScrollRail) findViewById(R.id.scrollRail)).attach((android.widget.ScrollView) findViewById(R.id.scroll));
        findViewById(R.id.btnLockTest).setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { testLock(); }
        });

        String id = getIntent().getStringExtra(EXTRA_ID);
        cam = Prefs.camera(this, id);
        isNew = cam == null;
        if (isNew) {
            cam = new Cam();
            cam.id = Prefs.newCameraId(this);
            cam.name = Prefs.cameras(this).isEmpty() ? "Kamera" : "Kamera " + (Prefs.cameras(this).size() + 1);
        }
        ((TextView) findViewById(R.id.tvTitle)).setText(isNew ? "Neue Kamera" : cam.displayName());
        findViewById(R.id.btnDelete).setVisibility(isNew ? View.GONE : View.VISIBLE);
        fill();

        findViewById(R.id.btnBack).setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { finish(); }
        });
        findViewById(R.id.btnSave).setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { save(); }
        });
        findViewById(R.id.btnTest).setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { test(); }
        });
        findViewById(R.id.btnDelete).setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { confirmDelete(); }
        });
    }

    @Override protected void onStart() { super.onStart(); AppState.started(); }
    @Override protected void onStop() { AppState.stopped(this, isChangingConfigurations()); super.onStop(); }

    private void fill() {
        etName.setText(cam.name);
        etHost.setText(cam.host);
        etUser.setText(cam.user);
        etPass.setText(cam.pass);
        cbHttps.setChecked(cam.https);
        etHttpPort.setText(cam.httpPort > 0 ? String.valueOf(cam.httpPort) : "");
        etRtspPort.setText(String.valueOf(cam.rtspPort));
        etRtspPath.setText(cam.rtspPath);
        cbDoorbell.setChecked(cam.doorbell);
        cbWake.setChecked(cam.wake);
        etLockUrl.setText(cam.lockUrl);
        etLockBody.setText(cam.lockBody);
        cbLockConfirm.setChecked(cam.lockConfirm);
        rgLockMethod.check("POST".equalsIgnoreCase(cam.lockMethod) ? R.id.rbLockPost : R.id.rbLockGet);
    }

    private Cam read() {
        Cam c = new Cam();
        c.id = cam.id;
        c.name = text(etName).isEmpty() ? text(etHost) : text(etName);
        c.host = text(etHost);
        c.user = text(etUser);
        c.pass = etPass.getText().toString();
        c.https = cbHttps.isChecked();
        c.httpPort = num(etHttpPort, 0);
        c.rtspPort = num(etRtspPort, 554);
        c.rtspPath = text(etRtspPath);
        c.doorbell = cbDoorbell.isChecked();
        c.wake = cbWake.isChecked();
        c.lockUrl = text(etLockUrl);
        c.lockBody = etLockBody.getText().toString();
        c.lockConfirm = cbLockConfirm.isChecked();
        c.lockMethod = rgLockMethod.getCheckedRadioButtonId() == R.id.rbLockPost ? "POST" : "GET";
        return c;
    }

    private void save() {
        Cam c = read();
        if (c.host.isEmpty()) {
            Toast.makeText(this, "Bitte IP-Adresse der Kamera eingeben", Toast.LENGTH_LONG).show();
            return;
        }
        List<Cam> list = Prefs.cameras(this);
        boolean replaced = false;
        for (int i = 0; i < list.size(); i++) {
            if (list.get(i).id.equals(c.id)) { list.set(i, c); replaced = true; }
        }
        if (!replaced) list.add(c);
        Prefs.saveCameras(this, list);
        if (list.size() == 1) Prefs.setCurrent(this, c.id);
        MotionService.reload(this);
        Toast.makeText(this, "Gespeichert", Toast.LENGTH_SHORT).show();
        finish();
    }

    private void confirmDelete() {
        new AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                .setTitle("Kamera entfernen?")
                .setMessage("„" + cam.displayName() + "“ wird aus der App entfernt. Die Kamera selbst bleibt unverändert.")
                .setPositiveButton("Entfernen", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int which) {
                        List<Cam> list = Prefs.cameras(CameraEditActivity.this);
                        for (int i = list.size() - 1; i >= 0; i--) {
                            if (list.get(i).id.equals(cam.id)) list.remove(i);
                        }
                        Prefs.saveCameras(CameraEditActivity.this, list);
                        MotionService.reload(CameraEditActivity.this);
                        finish();
                    }
                })
                .setNegativeButton("Abbrechen", null)
                .show();
    }

    /** Schloss-Webhook testweise auslösen. */
    private void testLock() {
        final String url = text(etLockUrl);
        final String method = rgLockMethod.getCheckedRadioButtonId() == R.id.rbLockPost ? "POST" : "GET";
        final String body = etLockBody.getText().toString();
        final TextView tv = findViewById(R.id.tvLockTest);
        if (url.isEmpty()) { tv.setText("Bitte zuerst eine URL eintragen."); return; }
        tv.setTextColor(getColor(R.color.textDim));
        tv.setText("Sende…");
        new Thread(new Runnable() {
            @Override public void run() {
                String msg;
                boolean ok = false;
                try {
                    int code = Webhook.call(url, method, body);
                    ok = code >= 200 && code < 300;
                    msg = (ok ? "✓ " : "⚠ ") + Webhook.describe(code);
                } catch (Exception e) {
                    msg = "⚠ Nicht erreichbar: " + e.getMessage();
                }
                final String m = msg;
                final boolean good = ok;
                runOnUiThread(new Runnable() {
                    @Override public void run() {
                        tv.setTextColor(getColor(good ? R.color.accent : R.color.warn));
                        tv.setText(m);
                    }
                });
            }
        }).start();
    }

    private void test() {
        final ReolinkApi api = ReolinkApi.from(read());
        tvTest.setTextColor(getColor(R.color.textDim));
        tvTest.setText("Teste Verbindung…");
        new Thread(new Runnable() {
            @Override public void run() {
                String msg;
                boolean ok;
                boolean bell = false;
                String model = "";
                int rtspPortFound = -1;
                try {
                    api.login();
                    model = api.model();
                    msg = "✓ Verbunden: " + api.deviceName();
                    bell = model.toLowerCase(Locale.ROOT).contains("doorbell");
                    ok = true;
                    // Livebild läuft über RTSP – separat prüfen
                    try {
                        int[] r = api.rtspSettings();
                        if (r[0] == 0) {
                            msg += "\n⚠ RTSP ist an der Kamera AUSGESCHALTET – ohne RTSP kein Livebild. "
                                    + "In der Reolink-App: Einstellungen → Netzwerk → Erweitert → Server-Einstellungen → RTSP aktivieren.";
                            ok = false;
                        } else {
                            rtspPortFound = r[1];
                        }
                    } catch (Exception ignored) {
                    }
                    int port = rtspPortFound > 0 ? rtspPortFound : num(etRtspPort, 554);
                    if (ok) {
                        if (portOpen(text(etHost), port)) {
                            msg += "\n✓ RTSP (Livebild) erreichbar auf Port " + port;
                        } else {
                            msg += "\n⚠ RTSP-Port " + port + " nicht erreichbar – RTSP an der Kamera aktivieren bzw. Port prüfen.";
                            ok = false;
                        }
                    }
                } catch (Exception ex) {
                    msg = "⚠ Fehlgeschlagen: " + ex.getMessage()
                            + "\nTipp: HTTPS/HTTP-Einstellung und Port prüfen.";
                    ok = false;
                }
                final String m = msg;
                final boolean good = ok;
                final boolean isBell = bell;
                final int foundPort = rtspPortFound;
                runOnUiThread(new Runnable() {
                    @Override public void run() {
                        tvTest.setTextColor(getColor(good ? R.color.accent : R.color.warn));
                        tvTest.setText(isBell ? m + "\nTürklingel erkannt – Klingel-Erkennung aktiviert." : m);
                        if (isBell) cbDoorbell.setChecked(true);
                        // RTSP-Port aus der Kamera übernehmen
                        if (foundPort > 0) etRtspPort.setText(String.valueOf(foundPort));
                    }
                });
            }
        }).start();
    }

    /** Prüft, ob ein TCP-Port erreichbar ist (läuft im Hintergrund-Thread). */
    private static boolean portOpen(String host, int port) {
        java.net.Socket so = new java.net.Socket();
        try {
            so.connect(new java.net.InetSocketAddress(host, port), 3000);
            return true;
        } catch (Exception e) {
            return false;
        } finally {
            try { so.close(); } catch (Exception ignored) {}
        }
    }

    private static String text(EditText e) { return e.getText().toString().trim(); }

    private static int num(EditText e, int def) {
        try {
            return Integer.parseInt(e.getText().toString().trim());
        } catch (NumberFormatException ex) {
            return def;
        }
    }
}
