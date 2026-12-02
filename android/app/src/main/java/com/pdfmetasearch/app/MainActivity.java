package com.pdfmetasearch.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ProgressBar;

public class MainActivity extends Activity {
    private WebView webView;
    private ProgressBar progress;
    private SharedPreferences prefs;
    private static final String PREFS = "pdfmetasearch";
    private static final String KEY_URL = "backend_url";
    private static final String DEFAULT_BACKEND_URL = "https://pdf-metasearch-api-ttrw.onrender.com";

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.WHITE);

        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setMax(100);
        root.addView(progress, new LinearLayout.LayoutParams(-1, 5));

        webView = new WebView(this);
        webView.getSettings().setJavaScriptEnabled(true);
        webView.getSettings().setDomStorageEnabled(true);
        webView.getSettings().setLoadWithOverviewMode(true);
        webView.getSettings().setUseWideViewPort(true);
        webView.setWebChromeClient(new WebChromeClient() {
            @Override public void onProgressChanged(WebView view, int newProgress) {
                progress.setProgress(newProgress);
                progress.setVisibility(newProgress == 100 ? View.GONE : View.VISIBLE);
            }
        });
        webView.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                String host = uri.getHost() == null ? "" : uri.getHost();
                String current = prefs.getString(KEY_URL, "");
                Uri base = Uri.parse(current);
                if (host.equals(base.getHost())) return false;
                startActivity(new Intent(Intent.ACTION_VIEW, uri));
                return true;
            }
        });
        root.addView(webView, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);

        String saved = prefs.getString(KEY_URL, DEFAULT_BACKEND_URL);
        if (saved == null || saved.trim().isEmpty()) saved = DEFAULT_BACKEND_URL;
        prefs.edit().putString(KEY_URL, saved).apply();
        loadBackend(saved);
    }

    private void showBackendDialog() {
        final EditText input = new EditText(this);
        input.setSingleLine(true);
        input.setHint("https://tu-servicio.onrender.com");
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        new AlertDialog.Builder(this)
            .setTitle("Conectar PDF MetaSearch")
            .setMessage("Ingresá la dirección HTTPS del servidor donde está publicado el backend.")
            .setView(input)
            .setCancelable(false)
            .setPositiveButton("Conectar", (dialog, which) -> {
                String url = input.getText().toString().trim();
                if (!url.startsWith("https://") || url.length() < 12) {
                    new AlertDialog.Builder(this)
                        .setMessage("Ingresá una dirección HTTPS válida.")
                        .setPositiveButton("Volver", (d, w) -> showBackendDialog())
                        .show();
                    return;
                }
                prefs.edit().putString(KEY_URL, url.replaceAll("/+$", "")).apply();
                loadBackend(prefs.getString(KEY_URL, ""));
            })
            .setNegativeButton("Salir", (dialog, which) -> finish())
            .show();
    }

    private void loadBackend(String url) {
        webView.loadUrl(url);
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        menu.add("Cambiar servidor").setShowAsAction(MenuItem.SHOW_AS_ACTION_NEVER);
        menu.add("Actualizar").setShowAsAction(MenuItem.SHOW_AS_ACTION_NEVER);
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem item) {
        if ("Cambiar servidor".contentEquals(item.getTitle())) {
            prefs.edit().remove(KEY_URL).apply();
            showBackendDialog();
            return true;
        }
        if ("Actualizar".contentEquals(item.getTitle())) {
            webView.reload();
            return true;
        }
        return super.onOptionsItemSelected(item);
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) webView.goBack();
        else super.onBackPressed();
    }
}
