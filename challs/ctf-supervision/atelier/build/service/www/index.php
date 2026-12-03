<?php

$file = $_GET['file'] ?? 'index.txt';

// Vulnérabilité LFI volontaire
echo "<h2>Lecture de fichier : ?file=</h2>";
echo "<pre>";
echo htmlspecialchars($file) . "\n\n";

echo @file_get_contents($file);
echo "</pre>";

?>
