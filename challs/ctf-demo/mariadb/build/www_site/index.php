<html>
<?php 

function get_flag(){

    $ret="DB ERROR";
    $host = '127.0.0.1:3306';  // Serveur MySQL
    $user = 'mysql_user';  // Votre nom d'utilisateur MySQL
    $passwd = 'my_user_password';  // Votre mot de passe MySQL
    $dbname = 'chall_flag';  // Nom de la base de données
    $charset = 'utf8mb4';
    $options = [
        PDO::ATTR_ERRMODE            => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
        PDO::ATTR_EMULATE_PREPARES   => false,
    ];

    try {
        $mysqli_pdo = new PDO("mysql:host=$host;dbname=$dbname;charset=$charset",$user, $passwd,$options);
    } catch (PDOException $e) {
        print "DB Connect failed: " . $e->getMessage() . "<br/>";
        die();
    }


    $query = "SELECT * FROM flags;";
    $stmt = $mysqli_pdo->prepare($query);
    if ($stmt->execute()) {
        if ($row = $stmt->fetch()) {
            $ret= implode(" - ", $row);//['value'];
        }
    }
    return $ret;
}

?>


<body class="bg-body-secondary">
    <br><br>
    <h2 class="text-center">Demo NGinx et MariaDB</h2>
    <h3 class="text-center">[<?php echo get_flag(); ?>]</h3>
</body>
</html>
