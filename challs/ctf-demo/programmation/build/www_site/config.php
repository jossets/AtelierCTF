<?php  

$python_print='{
    "tests": [
        {
            "title": "Test 01",
            "args": [  ],            
            "output":"ESNA"            ,
            "showexpectedoutput": true
        }
    ],
    "flag":"ESNA_demo_python_print"
}';
$testsets["python_print"] = $python_print;


$python_mul='{
    "tests": [
        {
            "title": "Test 01",
            "args": [ "1", "2" ],            
            "output":"2"            ,
            "showexpectedoutput": true
        },
        {
            "title": "Test 02",
            "args": [ "2", "3" ],            
            "output":"6",
            "showexpectedoutput": false
        }
    ],
    "flag":"ESNA_demo_python_mul"
}';
$testsets["python_mul"] = $python_mul;


$python_add='{
    "tests": [
        {
            "title": "Test 01",
            "args": [ "1", "2" ],            
            "output":"3"            ,
            "showexpectedoutput": true
        },
        {
            "title": "Test 02",
            "args": [ "2", "3" ],            
            "output":"5",
            "showexpectedoutput": false
        }
    ],
    "flag":"ESNA_demo_python_addition"
}';
$testsets["python_add"] = $python_add;
?>
