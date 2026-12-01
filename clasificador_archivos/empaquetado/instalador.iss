; Instalador de Windows (Inno Setup 6) del Clasificador de Archivos.
; Lo compila automáticamente GitHub Actions (.github/workflows/clasificador-windows.yml).

#ifndef MiVersion
  #define MiVersion "1.0.0"
#endif

[Setup]
AppId={{6B1F3C52-8E3A-4D1B-9F0C-5A7E2C4D9B11}
AppName=Clasificador de Archivos
AppVersion={#MiVersion}
AppPublisher=Suministros Ramón
AppPublisherURL=https://github.com/suministrosramon/Suministros-Ramon
DefaultDirName={localappdata}\Programs\Clasificador de Archivos
DefaultGroupName=Clasificador de Archivos
DisableProgramGroupPage=yes
; Se instala solo para el usuario actual: no pide permisos de administrador
PrivilegesRequired=lowest
OutputDir=salida
OutputBaseFilename=Instalar_ClasificadorArchivos_{#MiVersion}
SetupIconFile=icono.ico
UninstallDisplayIcon={app}\ClasificadorArchivos.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "escritorio"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[Files]
Source: "..\dist\ClasificadorArchivos\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Clasificador de Archivos"; Filename: "{app}\ClasificadorArchivos.exe"
Name: "{group}\Manual (LEEME)"; Filename: "{app}\LEEME.txt"
Name: "{group}\Desinstalar Clasificador de Archivos"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Clasificador de Archivos"; Filename: "{app}\ClasificadorArchivos.exe"; Tasks: escritorio

[Run]
Filename: "{app}\ClasificadorArchivos.exe"; Description: "Abrir el Clasificador de Archivos"; Flags: nowait postinstall skipifsilent
