FROM splunk/splunk

ENV SPLUNK_START_ARGS='--accept-license' 
ENV SPLUNK_PASSWORD='admin123456'

# edit_monitor - Required to make the "Add Data" option show up in the settings menu.
# indexes_edit - Required to make the users index name show up in the Indexes drop down when uploading the file.
# edit_tcp - Required to get the file to actually upload. Without this capability the file upload would hang.
# search - Required so the user can preview the uploaded file.
