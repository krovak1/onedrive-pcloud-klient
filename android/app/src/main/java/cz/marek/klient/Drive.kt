package cz.marek.klient

import android.accounts.Account
import com.google.android.gms.auth.api.identity.AuthorizationRequest
import com.google.android.gms.auth.api.identity.Identity
import com.google.android.gms.common.api.Scope
import com.google.android.gms.tasks.Tasks
import okhttp3.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.*
import java.io.*
import java.util.concurrent.TimeUnit

object Drive : Cloud("gd","Disk Google") {
    private const val API = "https://www.googleapis.com/drive/v3/"
    private const val FOLDER = "application/vnd.google-apps.folder"
    private const val F = "id,name,parents,mimeType,trashed,size,modifiedTime,sha1Checksum,ownedByMe,shared,imageMediaMetadata,videoMediaMetadata,version"
    override val web = "https://drive.google.com/"
    override val root get() = acc.optString("root","root")
    private var access = ""
    private var until = 0L
    fun authRequest():AuthorizationRequest {
        val b=AuthorizationRequest.builder().setRequestedScopes(listOf(Scope("https://www.googleapis.com/auth/drive")))
        val email=acc.optString("email")
        if(email.isNotBlank()) b.setAccount(Account(email,"com.google"))
        return b.build()
    }
    @Synchronized fun connect(t:String) {
        val email=json("about?fields=user",bearer=t).getJSONObject("user").getString("emailAddress")
        val dir=json("files/root?fields=id",bearer=t).getString("id")
        if(logged() && root!=dir) throw CloudError("Před změnou účtu se odhlaste.")
        acc=JSONObject().put("email",email).put("root",dir)
        access=t
        until=System.currentTimeMillis()+3000000
    }
    @Synchronized override fun logout(){access="";until=0;super.logout()}
    @Synchronized fun token():String {
        if(!logged()) throw CloudError("Chybí účet Google.",401)
        if(access.isEmpty() || System.currentTimeMillis()>=until) {
            val r=try { Tasks.await(Identity.getAuthorizationClient(App.ctx).authorize(authRequest()),45,TimeUnit.SECONDS) }
                catch(e:Exception){throw CloudError("Nelze obnovit přihlášení Google. Zkontrolujte připojení a účet.",401)}
            access=r.accessToken?:throw CloudError("Potvrďte přístup k Disku.",401)
            until=System.currentTimeMillis()+3000000
        }
        return access
    }
    private fun endpoint(path:String,vararg params:Pair<String,String>)=
        (API+path).toHttpUrl().newBuilder().apply { for((k,v) in params) if(v.isNotEmpty()) addQueryParameter(k,v) }.build()
    private fun json(path:String,method:String="GET",body:JSONObject?=null,bearer:String?=null):JSONObject {
        val b=Request.Builder().url(API+path).method(method,body?.toString()?.toRequestBody("application/json".toMediaType()))
        if(bearer!=null)b.header("Authorization","Bearer "+bearer)
        return call(b.build()).use { response(it) }
    }
    private fun call(req:Request):Response {
        val r=Net.http.newCall(req).execute()
        if(!r.isSuccessful) r.use {
            if(it.code==401){synchronized(this){until=0};App.ui { Sync.expired=true }}
            throw Net.error(it)
        }
        return r
    }
    private fun response(r:Response)=JSONObject(r.body?.string().orEmpty().ifBlank { "{}" })
    private fun quote(s:String)=s.replace("\\","\\\\").replace("'","\\'")
    private fun record(o:JSONObject):Item {
        val img=o.optJSONObject("imageMediaMetadata")
        val vid=o.optJSONObject("videoMediaMetadata")
        val meta=img?:vid
        val dir=o.optString("mimeType")==FOLDER
        val m=Core.parseIso(o.optString("modifiedTime"))
        val taken=img?.optString("time")?.let { runCatching { java.time.LocalDateTime.parse(it,java.time.format.DateTimeFormatter.ofPattern("yyyy:MM:dd HH:mm:ss")).atZone(java.time.ZoneId.systemDefault()).toInstant().toEpochMilli() }.getOrNull() }
        val hash=o.optString("sha1Checksum").ifEmpty { if(dir) "" else "v:"+o.optString("version") }
        return Item(o.getString("id"),o.optJSONArray("parents")?.optString(0)?:"",o.getString("name"),dir,
            o.optLong("size"),m,taken?:m,hash,meta?.optInt("width")?:0,meta?.optInt("height")?:0,
            vid?.optLong("durationMillis")?:0,if(!o.optBoolean("ownedByMe",true))2 else if(o.optBoolean("shared"))1 else 0)
    }
    override fun quota():Quota {
        val o=json("about?fields=user,storageQuota")
        val q=o.getJSONObject("storageQuota")
        return Quota(o.getJSONObject("user").optString("emailAddress"),q.optLong("usage"),q.optLong("limit"))
    }
    private fun listing(q:String,page:String="")=call(Request.Builder().url(endpoint("files","q" to q,"spaces" to "drive","pageSize" to "1000","pageToken" to page,"fields" to "nextPageToken,incompleteSearch,files("+F+")")).build()).use {
        response(it).also { x -> if(x.optBoolean("incompleteSearch")) throw CloudError("Neúplný seznam Disku.") }
    }
    private fun list(q:String):List<Item> {
        val out=mutableListOf<Item>()
        var page=""
        do {
            val o=listing(q,page)
            out+=o.optJSONArray("files").objects().map(::record)
            page=o.optString("nextPageToken")
        } while(page.isNotEmpty())
        return out
    }
    override fun children(id:String)=list("'"+quote(id)+"' in parents and trashed=false")
    override fun item(id:String)=record(json("files/"+id+"?fields="+F))
    override fun search(q:String)=list("trashed=false and fullText contains '"+quote(q)+"'")
    override fun changes(from:String,save:(String)->Unit,sink:(List<Item>,List<String>)->Unit):String {
        if(from.isEmpty() || from.startsWith("scan:")){
            val start=if(from.isEmpty()) json("changes/startPageToken").getString("startPageToken") else from.split(':',limit=3)[1]
            var page=from.substringAfter("scan:","").substringAfter(':',"")
            do {
                val o=listing("trashed=false",page)
                sink(o.optJSONArray("files").objects().map(::record),emptyList())
                page=o.optString("nextPageToken")
                if(page.isNotEmpty()) save("scan:"+start+":"+page)
            } while(page.isNotEmpty())
            return start
        }
        var page=from
        while(true){
            val u=endpoint("changes","pageToken" to page,"spaces" to "drive","fields" to "nextPageToken,newStartPageToken,changes(fileId,removed,file("+F+"))")
            val o=try { call(Request.Builder().url(u).build()).use { response(it) } }catch(e:CloudError){if(e.code==410)throw Reset();throw e}
            val changed=linkedMapOf<String,Item?>()
            for(c in o.optJSONArray("changes").objects()){
                val f=c.optJSONObject("file")
                val id=c.getString("fileId")
                if(id!=root)changed[id]=if(c.optBoolean("removed")||f==null||f.optBoolean("trashed")) null else record(f)
            }
            sink(changed.values.filterNotNull(),changed.filterValues { it==null }.keys.toList())
            page=o.optString("nextPageToken")
            if(page.isEmpty())return o.getString("newStartPageToken")
            save(page)
        }
    }
    private fun meta(parent:String,name:String)=JSONObject().put("name",name).put("parents",JSONArray().put(parent))
    private fun patch(id:String,body:JSONObject,extra:String="")=record(json("files/"+id+"?fields="+F+extra,"PATCH",body))
    override fun mkdir(parent:String,name:String)=record(json("files?fields="+F,"POST",meta(parent,name).put("mimeType",FOLDER)))
    override fun rename(item:Item,name:String)=patch(item.id,JSONObject().put("name",name))
    override fun move(item:Item,parent:String)=patch(item.id,JSONObject(),"&addParents="+parent+if(item.parent.isEmpty()) "" else "&removeParents="+item.parent)
    override fun copy(item:Item,parent:String,name:String){
        if(item.dir)throw CloudError("Pro kopii vyberte jednotlivé soubory.")
        json("files/"+item.id+"/copy","POST",meta(parent,name))
    }
    override fun delete(item:Item){patch(item.id,JSONObject().put("trashed",true))}
    override fun url(id:String):String {
        val mime=json("files/"+id+"?fields=mimeType").optString("mimeType")
        if(mime.startsWith("application/vnd.google-apps."))throw CloudError("Dokument Google otevřete na webu Disku.")
        return API+"files/"+id+"?alt=media"
    }
    override fun thumb(id:String,px:Int,crop:Boolean):Request {
        val u=json("files/"+id+"?fields=thumbnailLink").optString("thumbnailLink")
        if(!u.startsWith("https://"))throw CloudError("Náhled chybí.")
        val link=u.toHttpUrl()
        if(!link.host.endsWith(".googleusercontent.com") && !link.host.endsWith(".google.com"))throw CloudError("Neplatný náhled.")
        return Request.Builder().url(link).header("Authorization","Bearer "+token()).build()
    }
    override fun localHash(s:InputStream)=Core.sha1(s)
    override fun remoteHash(item:Item)=item.hash.takeUnless { it.startsWith("v:") }.orEmpty()
    override fun upload(parent:String,name:String,src:Source,replace:Boolean,progress:Progress):Item {
        val matches=list("'"+quote(parent)+"' in parents and name='"+quote(name)+"' and trashed=false")
        if(matches.size>1 || matches.any { it.dir } || matches.isNotEmpty() && !replace)throw CloudError("Položka se stejným názvem už existuje.",409)
        return send(parent,name,src,matches.singleOrNull()?.id,progress)
    }
    private fun send(parent:String,name:String,src:Source,id:String?,progress:Progress):Item {
        val metadata=if(id==null)meta(parent,name) else JSONObject()
        if(src.modified>0)metadata.put("modifiedTime",java.time.Instant.ofEpochMilli(src.modified).toString())
        val target="https://www.googleapis.com/upload/drive/v3/files"+(id?.let { "/"+it }?:"")+"?uploadType=resumable&fields="+F
        val init=Request.Builder().url(target).header("X-Upload-Content-Length",src.size.toString())
            .method(if(id==null)"POST" else "PATCH",metadata.toString().toRequestBody("application/json".toMediaType())).build()
        val session=call(init).use { it.header("Location")?.toHttpUrl() }?:throw CloudError("Chybí relace nahrávání.")
        if(!session.isHttps || session.host!="www.googleapis.com" || session.port!=443)throw CloudError("Neplatná relace.")
        val buf=ByteArray(4*1024*1024)
        src.open().use { stream ->
            var sent=0L
            do {
                val n=minOf(buf.size.toLong(),src.size-sent).toInt()
                DataInputStream(stream).readFully(buf,0,n)
                val b=Request.Builder().url(session).put(buf.toRequestBody(null,0,n))
                if(n>0)b.header("Content-Range","bytes "+sent+"-"+(sent+n-1)+"/"+src.size)
                Net.http.newCall(b.build()).execute().use { r ->
                    if(r.isSuccessful){val item=record(response(r));progress(src.size);return item}
                    if(r.code!=308)throw Net.error(r)
                    if(r.header("Range")!="bytes=0-"+(sent+n-1))throw CloudError("Disk nepotvrdil celou část souboru.")
                    sent+=n
                    progress(sent)
                }
            }while(sent<src.size)
        }
        throw CloudError("Nahrání nebylo potvrzeno.")
    }
    override val canEditLink=true
    override fun link(item:Item,edit:Boolean,expires:Long,password:String):String {
        if(expires!=0L || password.isNotEmpty())throw CloudError("Tento odkaz nepodporuje heslo ani vypršení.")
        val path="files/"+item.id
        val url=json(path+"?fields=webViewLink").getString("webViewLink")
        json(path+"/permissions","POST",JSONObject().put("type","anyone").put("role",if(edit)"writer" else "reader").put("allowFileDiscovery",false))
        return url
    }
    override fun links()=Db.sharedByMe().map { Link(it.id,"","Sdílená položka",it) }
    override fun unshare(l:Link) {
        val p="files/"+l.id+"/permissions"
        val perm=json(p+"?fields=permissions(id,type)").optJSONArray("permissions").objects().firstOrNull { it.optString("type")=="anyone" }
            ?:throw CloudError("Veřejný odkaz nebyl nalezen. Sdílení konkrétním lidem spravujte na webu.")
        json(p+"/"+perm.getString("id"),"DELETE")
    }
    override fun versions(item:Item):List<Version> {
        val revs=mutableListOf<JSONObject>()
        var page=""
        do {
            val url=endpoint("files/"+item.id+"/revisions","fields" to "nextPageToken,revisions(id,modifiedTime,size)","pageToken" to page)
            val o=call(Request.Builder().url(url).build()).use { response(it) }
            revs+=o.optJSONArray("revisions").objects()
            page=o.optString("nextPageToken")
        }while(page.isNotEmpty())
        return revs.asReversed().mapIndexed { n,o -> Version(o.getString("id"),Core.parseIso(o.optString("modifiedTime")),o.optLong("size"),n==0) }
    }
    override fun restoreVersion(item:Item,v:Version) {
        val f=File.createTempFile("rev",".tmp",App.ctx.cacheDir)
        try {
            Net.download({API+"files/"+item.id+"/revisions/"+v.id+"?alt=media"},f,v.size){}
            send(item.parent,item.name,Source(f.length(),System.currentTimeMillis()){f.inputStream()},item.id){}
        }finally{f.delete();File(f.path+".part").delete()}
    }
    override fun trash()=list("trashed=true and 'me' in owners").map { Trashed(it,it.modified) }
    override fun restore(t:Trashed){patch(t.item.id,JSONObject().put("trashed",false))}
    override val canPurge=false
    override fun purge(t:Trashed?)=throw CloudError("Trvalé smazání proveďte na webu Disku.")
}
