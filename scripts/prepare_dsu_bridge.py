"""Apply DSU extension to a private staging copy of the existing whatsapp-reports release."""
from pathlib import Path
import sys,shutil
root=Path(sys.argv[1])
bridge=root/'bridge/main.go'
runner=root/'cloud_runner.py'
docker=root/'Dockerfile'
s=bridge.read_text(encoding='utf8')
start=s.index('http.HandleFunc("/api/mantri-group"')
end=s.index('http.HandleFunc("/api/status"',start)
assert '/api/dsu-group' not in s and 'func prepareMantriGroup' not in s
check=s[start:end].replace('mantri-group','dsu-group').replace('MANTRI_GROUP','DSU_GROUP')
s=s[:end]+check+s[end:]
s=s.replace('// Document types (for any other file type)', '''case "xlsx":
            mediaType = whatsmeow.MediaDocument
            mimeType = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        // Document types (for any other file type)''')
s=s.replace('msg.DocumentMessage = &waProto.DocumentMessage{','''msg.DocumentMessage = &waProto.DocumentMessage{
                FileName: proto.String(mediaPath[strings.LastIndex(mediaPath, "/")+1:]),''')
bridge.write_text(s,encoding='utf8')
code=runner.read_text(encoding='utf8')
anchor='    threading.Thread(target=bridge_loop, daemon=True).start()'
assert code.count(anchor)==1
code=code.replace(anchor,'''    if os.getenv("DSU_SENDER_CONFIG"):
        from dsu_cloud_sender import serve as serve_dsu
        dsu = json.loads(os.environ["DSU_SENDER_CONFIG"])
        os.environ.update(DSU_GROUP_NAME=dsu["group"], DSU_GROUP_JID=dsu["jid"])
        threading.Thread(target=serve_dsu,args=(STOP, DATA, BRIDGE_URL, verify_sender, verify_bridge),
                         daemon=True,name="dsu-sender").start()
'''+anchor)
runner.write_text(code,encoding='utf8')
docker.write_text(docker.read_text().replace('COPY mantri_sender.py','COPY dsu_cloud_sender.py mantri_sender.py'))
shutil.copyfile(Path(__file__).with_name('dsu_cloud_sender.py'),root/'dsu_cloud_sender.py')
