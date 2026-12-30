package cz.marek.klient

import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat

/**
 * Běží jen během přihlašování v prohlížeči. Bez ní by Android aplikaci na pozadí po chvíli uspal a odpojil od sítě
 * a delší přihlášení (Microsoft s ověřením v telefonu) by se nedokončilo.
 */
class LoginService : Service() {
    companion object {
        private const val CH = "prihlaseni"
        fun start(ctx: Context = App.ctx) = try {
            androidx.core.content.ContextCompat.startForegroundService(ctx, Intent(ctx, LoginService::class.java)); Unit
        } catch (e: Exception) { android.util.Log.w(App.TAG, "služba přihlášení: ${e.message}"); Unit }
        fun stop(ctx: Context = App.ctx) { ctx.stopService(Intent(ctx, LoginService::class.java)) }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val open = PendingIntent.getActivity(this, 1, Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
        val n = NotificationCompat.Builder(this, CH).setSmallIcon(R.drawable.ic_oznameni)
            .setContentTitle("Přihlášení ke cloudu").setContentText("Dokončete přihlášení v prohlížeči").setContentIntent(open)
            .setOngoing(true).build()
        try {
            ServiceCompat.startForeground(this, 71, n, if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else 0)
        } catch (e: Exception) { stopSelf() }
        return START_NOT_STICKY
    }

    override fun onTimeout(startId: Int, fgsType: Int) { stopSelf() }
}
