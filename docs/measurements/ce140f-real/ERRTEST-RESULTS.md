# CE-140F

1. OPEN "NOFILE.DAT" FOR INPUT AS#2
  - ERROR 8
  
2. LOAD "NOFILE.BAS"
  - ERROR 8
  
3. KILL "NOFILE.DAT"
  - ERROR 1
   KILL "X:NOFILE.DAT"
  - ERROR 8
  
4. NAME "X:MOFILE.DAT" AS "NOFX.DAT"
  - ERROR 8
  
5. SET "X:NOFILE.DAT","P"
   SET "X:NOFILE.DAT"," "
  - ERROR 8

6. EOF (3)
  - ERROR 8
  
7. LOF (3)
  - ERROR 8
  
8. LOC (3)
  - ERROR 8
  
9. CLOSE #3
  - no message

# CE-140F Emulator

1. OPEN "NOFILE.DAT" FOR INPUT AS#2
  - ERROR 1
  
2. LOAD "NOFILE.BAS"
  - ERROR 1
  
3. KILL "NOFILE.DAT"
  - ERROR 1
   KILL "X:NOFILE.DAT"
  - ERROR 1
  
4. NAME "X:NOFILE.DAT" AS "NOFX.DAT"
  - ERROR 1
  
5. SET "X:NOFILE.DAT","P"
   SET "X:NOFILE.DAT"," "
  - ERROR 1

6. EOF (3)
  - ERROR 1
  
7. LOF (3)
  - ERROR 1
  
8. LOC (3)
  - ERROR 1
  
9. CLOSE #3
  - no message
  
# CE-140F Emulator mit "disk_not_found_status": 16

1. OPEN "NOFILE.DAT" FOR INPUT AS#2
  - ERROR 1
  
2. LOAD "NOFILE.BAS"
  - ERROR 8
  
3. KILL "NOFILE.DAT"
  - ERROR 1
   KILL "X:NOFILE.DAT"
  - ERROR 1
  
4. NAME "X:NOFILE-DAT" AS "NOFX.DAT"
  - ERROR 1
  
5. SET "X:NOFILE-DAT","P"
   SET "X:NOFILE-DAT"," "
  - ERROR 1

6. EOF (3)
  - ERROR 1
  
7. LOF (3)
  - ERROR 1
  
8. LOC (3)
  - ERROR 1
  
9. CLOSE #3
  - no message
  
