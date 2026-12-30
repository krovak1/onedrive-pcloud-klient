package cz.marek.klient

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapShader
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Shader
import android.graphics.drawable.BitmapDrawable
import android.view.View
import android.widget.RemoteViews
import coil.imageLoader
import coil.request.ImageRequest
import java.time.LocalDate
import kotlinx.coroutines.launch

/** Widgety: vzpomínka z tohoto dne (nebo náhodná starší fotka) a rychlé akce s místem v cloudu. */
object Widgets {
    fun update() { for (k in listOf(MemoryWidget::class.java, ActionsWidget::class.java)) App.ctx.let { c -> val ids = AppWidgetManager.getInstance(c).getAppWidgetIds(ComponentName(c, k)); if (ids.isNotEmpty()) c.sendBroadcast(Intent(c, k).setAction(AppWidgetManager.ACTION_APPWIDGET_UPDATE).putExtra(AppWidgetManager.EXTRA_APPWIDGET_IDS, ids)) } }
    fun open(page: String): PendingIntent = PendingIntent.getActivity(App.ctx, page.hashCode(), Intent(App.ctx, MainActivity::class.java).putExtra("karta", page).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)

    fun round(b: Bitmap, r: Float): Bitmap {
        val o = Bitmap.createBitmap(b.width, b.height, Bitmap.Config.ARGB_8888)
        Canvas(o).drawRoundRect(0f, 0f, b.width.toFloat(), b.height.toFloat(), r, r, Paint(Paint.ANTI_ALIAS_FLAG).apply { shader = BitmapShader(b, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP) })
        return o
    }
}

class MemoryWidget : AppWidgetProvider() {
    override fun onUpdate(c: Context, m: AppWidgetManager, ids: IntArray) {
        val pending = goAsync()
        App.scope.launch {
            try {
                val v = RemoteViews(c.packageName, R.layout.widget_vzpominka)
                v.setOnClickPendingIntent(R.id.w_koren, Widgets.open("vzpominky"))
                // zámek platí i pro plochu
                val l = if (Cloud.now.logged() && !App.prefs.bool("zamek", false)) Gallery.load().filter { it.kind == Core.PHOTO } else emptyList()
                val mem = Gallery.memories(l, LocalDate.now()).flatMap { it.second }
                val pick = (mem.ifEmpty { l }).randomOrNull()
                val d = pick?.let { c.imageLoader.execute(ImageRequest.Builder(c).data(Files.picture(it, 800)).size(700, 700).allowHardware(false).build()).drawable }
                val b = (d as? BitmapDrawable)?.bitmap
                if (pick != null && b != null) {
                    v.setImageViewBitmap(R.id.w_foto, Widgets.round(b, b.width * .06f)); v.setViewVisibility(R.id.w_prazdno, View.GONE)
                    val y = LocalDate.now().year - Core.day(pick.taken).year
                    v.setTextViewText(R.id.w_text, if (mem.isNotEmpty()) Core.years(y) else Core.month(Core.day(pick.taken)))
                } else { v.setViewVisibility(R.id.w_prazdno, View.VISIBLE); v.setTextViewText(R.id.w_text, "") }
                m.updateAppWidget(ids, v)
            } finally { pending.finish() }
        }
    }
}

class ActionsWidget : AppWidgetProvider() {
    override fun onUpdate(c: Context, m: AppWidgetManager, ids: IntArray) {
        val v = RemoteViews(c.packageName, R.layout.widget_akce)
        for ((id, page) in listOf(R.id.w_nahrat to "nahrat", R.id.w_vyfotit to "vyfotit", R.id.w_skenovat to "skenovat", R.id.w_fotky to "photos", R.id.w_misto to "home")) v.setOnClickPendingIntent(id, Widgets.open(page))
        val q = App.prefs.str("kvota").split('\n')
        v.setTextViewText(R.id.w_misto, if (q.size == 3) "Volné ${Core.size(q[2].toLong() - q[1].toLong())} z ${Core.size(q[2].toLong())}" else c.getString(R.string.app_name))
        v.setProgressBar(R.id.w_pruh, 1000, if (q.size == 3 && q[2].toLong() > 0) (1000 * q[1].toLong() / q[2].toLong()).toInt() else 0, false)
        m.updateAppWidget(ids, v)
    }
}
