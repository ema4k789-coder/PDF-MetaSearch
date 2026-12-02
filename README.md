# PDF MetaSearch

Metabuscador de documentos PDF. Backend FastAPI con búsquedas simultáneas en fuentes académicas y web; aplicación Android WebView.

## Componentes
- `backend/`: API FastAPI e interfaz web.
- `android/`: aplicación Android.
- `.github/workflows/build-apk.yml`: compila el APK debug y lo publica como artefacto de GitHub Actions.

## APK
Cada cambio en `android/**` dispara automáticamente la compilación. El APK se encuentra en Actions → última ejecución → Artifacts → PDF-MetaSearch-APK.

## Backend
Desplegar el servicio Docker de la carpeta `backend` en un proveedor compatible. En Render, seleccionar como raíz `backend`. La app solicita la URL HTTPS del backend al abrirse por primera vez.

## Desarrollo
Backend: `pip install -r requirements.txt` y `uvicorn main:app --reload`.
Android: abrir la carpeta `android` en Android Studio o ejecutar `gradle assembleDebug`.
