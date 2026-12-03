<?php

// Création du dossier upload si inexistant
$uploadDir = __DIR__ . '/upload';
if (!is_dir($uploadDir)) {
    mkdir($uploadDir, 0777, true);
}

echo "<h1>Upload de fichier</h1>";

if ($_SERVER["REQUEST_METHOD"] === "POST" && isset($_FILES["file"])) {

    $fileName = $_FILES["file"]["name"];
    $tmpPath  = $_FILES["file"]["tmp_name"];
    $destPath = $uploadDir . '/' . $fileName;

    if (move_uploaded_file($tmpPath, $destPath)) {
        echo "<p>Fichier envoyé : <strong>$fileName</strong></p>";
        echo "<p>Chemin : <code>$destPath</code></p>";
    } else {
        echo "<p style='color:red;'>Échec de l’upload !</p>";
    }
}

?>

<form method="POST" enctype="multipart/form-data">
    <label for="file">Choisir un fichier :</label><br><br>
    <input type="file" name="file" id="file"><br><br>
    <button type="submit">Uploader</button>
</form>
