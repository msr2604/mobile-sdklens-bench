# Default keep rules for the benchmark's R8 builds: the parts of AGP's
# proguard-android-optimize.txt that matter for an app with no resources. Written for this
# benchmark; not copied from AGP.
-keepattributes AnnotationDefault,RuntimeVisibleAnnotations,RuntimeVisibleParameterAnnotations,RuntimeVisibleTypeAnnotations,Signature,InnerClasses,EnclosingMethod
-keepclasseswithmembernames,includedescriptorclasses class * { native <methods>; }
-keepclassmembers enum * { public static **[] values(); public static ** valueOf(java.lang.String); }
-keepclassmembers class * implements android.os.Parcelable { public static final ** CREATOR; }
-keepclassmembers class **.R$* { public static <fields>; }
-keepclassmembers class * extends android.app.Activity { public void *(android.view.View); }
-keepclassmembers public class * extends android.view.View { void set*(***); *** get*(); }
-keep class androidx.annotation.Keep
-keep @androidx.annotation.Keep class * { *; }
-keepclasseswithmembers class * { @androidx.annotation.Keep <methods>; }
-keepclasseswithmembers class * { @androidx.annotation.Keep <fields>; }
-keepclasseswithmembers class * { @androidx.annotation.Keep <init>(...); }
-dontwarn android.support.**
# Library R classes are not generated (resources are not compiled), so references to them
# are missing classes; report them as warnings only.
-ignorewarnings
